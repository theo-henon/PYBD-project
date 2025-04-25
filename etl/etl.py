from argparse import ArgumentError

import pandas as pd
import numpy as np
import sklearn
import glob
import time
import re
import timescaledb_model as tsdb
import os
from datetime import datetime
from dateutil import parser
import logging

from mylogging import getLogger
import multiprocessing
from collections import defaultdict
from functools import partial

TSDB = tsdb.TimescaleStockMarketModel
HOME = "/home/bourse/data/"  # we expect subdirectories boursorama and euronext
etl_logger = getLogger("etl", logging.DEBUG)


# =================================================
# Extract, Transform and Load data in the database
# =================================================

#
# private functions
#
def _files_get(dirpath):
    if os.path.isdir(dirpath):
        return [entry.path for entry in os.scandir(dirpath) if entry.is_file()]
    else:
        return []


_SUSPICIOUS_VOLUME_THRESHOLD = 100_000_000
_SQL_INT_MAX = 2_147_483_647
_N_PROCESSES = max(2, (multiprocessing.cpu_count() - 1) // 2 * 2)
_PER_PROCESS = 256
_BATCH_SIZE = _N_PROCESSES * _PER_PROCESS


def _dirs_get(dirpath):
    if os.path.isdir(dirpath):
        return [entry.path for entry in os.scandir(dirpath) if entry.is_dir()]
    else:
        return []


def _grouped_files_by_day_get(files):
    day_groups = defaultdict(list)
    for path in files:
        name = os.path.basename(path)
        parts = name.split(" ")
        if len(parts) < 2:
            continue
        day_groups[parts[1]].append(name)
    return day_groups


def _batch_update_companies(day_dfs, cids, next_cid):
    unique_companies = pd.concat(
        [df[["name", "symbol"]] for df in day_dfs],
        ignore_index=True,
    ).drop_duplicates()
    values = list()
    for _, company in unique_companies.iterrows():
        company_symbol = company["symbol"]
        company_name = company["name"]
        if company_symbol in cids:
            continue
        cid = db.search_company_id_by_symbol(company_symbol)
        if cid == 0:  # Not registered
            values.extend([company_name, company_symbol])
            cid = next_cid
            next_cid += 1
        cids[company_symbol] = cid
    if values:
        db.execute(
            f"""INSERT INTO companies (name, symbol) \
VALUES {','.join('(%s, %s)' for _ in range(len(values) // 2))};""",
            values,
        )
    return next_cid


def _batch_update_stocks(day_files, day_dfs, cids):
    # It is supposed `day_files` contains only unseen files
    amount = len(day_files)
    values = set()
    concat_dict = dict()
    for ii in range(amount):
        filename = day_files[ii]
        timestamp = parser.parse(filename[filename.find(" ") + 1: -4])
        timestamp_str = timestamp.strftime("%Y-%m-%d 00:00:00")
        df = day_dfs[ii].drop(columns=["symbol", "name"])
        df["last"] = pd.to_numeric(
            df["last"].astype(str).str.replace(r"[^0-9.]", "", regex=True)
        )
        for symbol in df.index:
            volume = df.loc[symbol, "volume"]
            price = df.loc[symbol, "last"]
            if volume == 0 or price == 0:
                continue
            values.add(
                f"('{timestamp_str}',\
{cids[symbol]},\
{price},\
{min(volume, _SQL_INT_MAX)})"
            )
        concat_dict[timestamp] = df
    if values:
        db.execute(
            f"""INSERT INTO stocks (date,cid,value,volume) \
VALUES {','.join(values)};"""
        )
    return pd.concat(concat_dict)


def _batch_update_daystocks(day_df, cids):
    day_df = day_df.sort_index(level=0, ascending=True)
    unique_symbols = day_df.index.get_level_values(level=1).unique()
    values = list()
    for symbol in unique_symbols:
        df = day_df.loc[(slice(None), symbol), :]
        df = df[df["last"] > 0]
        if df.empty:
            continue
        if (df["volume"] >= _SUSPICIOUS_VOLUME_THRESHOLD).any():
            lt = df[df["volume"] < _SUSPICIOUS_VOLUME_THRESHOLD]
            ge = df[df["volume"] >= _SUSPICIOUS_VOLUME_THRESHOLD]
            ge = ge.drop_duplicates(subset=["last", "volume"])
            df = pd.concat([lt, ge])
            df = df.sort_index(level=0, ascending=True)  # potentially useless
        volume = min(df["volume"].sum(), _SQL_INT_MAX)
        if volume == 0:
            continue
        std = df["last"].std()
        std = 0 if pd.isna(std) else std
        values.append(
            f"('{df.index[0][0]}',\
{cids[symbol]},\
{df.iloc[0]['last']},\
{df.iloc[-1]['last']},\
{df['last'].max()},\
{df['last'].min()},\
{volume},\
{df['last'].mean()},\
{std})"
        )
    if values:
        db.execute(
            f"""INSERT INTO daystocks (date,cid,open,close,high,low,volume,mean,std) \
VALUES {','.join(values)};"""
        )


def _store_batch(batch_files, batch_dfs):
    cids = dict()
    chunks_amount = len(batch_files)
    next_cid = db.next_cid
    for ii, (day_files, day_dfs) in enumerate(zip(batch_files, batch_dfs)):
        jj = 0
        while jj < len(day_files):
            if db.is_file_done(day_files[jj]):
                del day_files[jj]
                del day_dfs[jj]
            else:
                jj += 1
        if jj == 0:  # all files are done
            continue
        next_cid = _batch_update_companies(day_dfs, cids, next_cid)
        day_full_df = _batch_update_stocks(day_files, day_dfs, cids)
        _ = _batch_update_daystocks(day_full_df, cids)
        db.execute(
            f"""INSERT INTO file_done (name) \
VALUES {','.join('(%s)' for _ in range(jj))};""",
            day_files,
        )
        etl_logger.info(f"{ii + 1}/{chunks_amount} chunks")

        # Could have been let at the very end but on cri PCs it makes problems
        db.commit()


def _dataframes_get(files, year_path):
    return [pd.read_pickle(os.path.join(year_path, file)) for file in files]


def _store_year(year_path):
    files = _files_get(year_path)
    groups = _grouped_files_by_day_get(files)
    days = list(groups)
    days_amount = len(days)
    day_batches = [
        days[ii: min(days_amount, ii + _N_PROCESSES)]
        for ii in range(0, days_amount, _N_PROCESSES)
    ]
    year = os.path.basename(year_path)
    files_amount = len(files)
    files_count = 0
    etl_logger.info(f"Start indexing year {year}, 0/{files_amount} files")
    for batch in day_batches:
        batch_files = [groups[day] for day in batch]
        files_count += sum(
            len(batch) for batch in batch_files
        )  # batch_files might be modifed in _store_batch
        with multiprocessing.Pool(processes=_N_PROCESSES) as pool:
            batch_dfs = pool.map(
                partial(_dataframes_get, year_path=year_path), batch_files
            )
        _store_batch(batch_files, batch_dfs)
        etl_logger.info(f"Year {year}, {files_count}/{files_amount} files")
    etl_logger.info(f"Year {year} done")


def _reset_db():
    db.execute(
        """DELETE FROM file_done;
DELETE FROM companies;
DELETE FROM stocks;
DELETE from daystocks;
ALTER SEQUENCE company_id_seq RESTART WITH 1;"""
    )
    db.commit()


#
# decorator
#
def timer_decorator(func):
    def wrapper(*args, **kwargs):
        start_time = time.time()
        result = func(*args, **kwargs)
        end_time = time.time()
        print(f"{func.__name__} run in {(end_time - start_time):.2f} seconds.")
        return result

    return wrapper


#
# public functions
#
@timer_decorator
def store_website(website="boursorama"):
    website_path = os.path.join("data", website)
    if not os.path.isdir(website_path):
        raise RuntimeError(f"{website_path} is not a directory")
    year_paths = _dirs_get(website_path)
    amount_to_store = len(year_paths)
    etl_logger.info(f"Start indexing website {website}, 0/{amount_to_store} years")
    for ii, year_path in enumerate(year_paths):
        _store_year(year_path)
        etl_logger.info(
            f"Website {website}, stored {ii + 1}/{amount_to_store} years",
        )


if __name__ == '__main__':
    print("Go Extract Transform and Load")
    pd.set_option('display.max_columns', None)  # usefull for debugging

    db = tsdb.TimescaleStockMarketModel('bourse', 'ricou', 'db', 'monmdp')  # inside docker
    # db = tsdb.TimescaleStockMarketModel('bourse', 'ricou', 'localhost', 'monmdp') # outside docker

    # _reset_db()
    store_website()
    db.commit()

    print("Done Extract Transform and Load")
