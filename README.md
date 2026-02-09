# Tips Architecture

## Pour MacOS

- Utiliser Docker Desktop pour build le projet !

- Pour les Makefile si vous avez des problèmes pour build les images analyzer et/ou dashboard vous pouvez remplacer tar par gtar.

- Au moment d'indexer les fichiers des 5 années il est possible que vous ayez une erreure du type "to many files open" dans ce cas, utiliser la commande ulimit -n 10240 (ou autre valeurs en sachant que la valeur par défaut est 256)

# Remarques Générales

## DOCKER

### Configuration des données

```bash
$ pwd
.../bourse
$ mkdir data
$ cd data
$ mv ~/Downloads/boursorama.tar .
$ tar -xf boursorama.tar
$ rm -rf boursorama.tar
$ ls boursorama/
2019 2020 2021 2022 2023
```

### Lancement

D'après nos expériences sur les PC CRI, la première fois que le projet est lancé, le code de l'analyseur ne démarre pas. Même après avoir ajouté une dépendance pour l'analyseur sur le service de base de données. Redémarrez pour que cela fonctionne.

Pour savoir si l'analyseur a démarré, vous devrez consulter les logs:

```
${date} - analyzer - INFO - Start indexing bousorama, 0/5 years
```

Cela signifie que l'analyseur a commencé à indexer tous les fichiers.

### Commande simple pour lancer le projet

```bash
$ pwd
.../bourse
$ cd docker
$ cd analyzer && make && cd ../dashboard && make && cd .. && docker compose up
```

## ANALYSER

### Problèmes rencontrés pour le traitement de données

#### Limites

Les deux colonnes qui peuvent poser problème dans ce sujet sont le volume et l'identifiant de l'entreprise (company id).

| Type SQL | Limites                        |
| -------- | ------------------------------ |
| INT      | -2,147,483,648 à 2,147,483,647 |
| SMALLINT | -32,768 à 32,767               |

Le fait que ces types soient signés est très dommageable.

Après avoir indexé l'ensemble des données, il y avait un peu plus de 8000 entreprises au total, ce qui est bien en deçà de la limite positive de SMALLINT.

Pour le volume, c'est souvent plus compliqué. Il existe plusieurs cas de figure pour lesquels le volume pose problème, notamment:

1. Volume nul
2. Somme des volumes vendus d'une action par jour dépassant `INT_MAX`
3. Volume supérieur à `INT_MAX`

Pour chacun de ces problèmes, des solutions ont été implémentées:

1. Ignorer
2. Plafonner le résultat à INT_MAX

   - Enregistrements non suspects: dans ce cas, un simple plafonnement suffit
   - Enregistrements suspects:\
     Ce n'est pas seulement une question de volume trop grand, mais une succession d'enregistrements où le prix et le volume ne changent pas **ET** où le volume est plus grand qu'un certain seuil. Dans ce cas, seul un enregistrement de cette suite est retenu.\
     On appelle enregistrements suspects (en **gras**) une suite du genre :
     |Action|Prix|Volume|
     |------|----|------|
     |A|3.99|10|
     |A|**4.02**|**123,456,789**|
     |A|**4.02**|**123,456,789**|
     |A|**4.02**|**123,456,789**|
     |A|**4.02**|**123,456,789**|
     |A|4.05|200,000,000|
     |B|19.56|333,333,333|

3. Plafonner le résultat à INT_MAX

#### Valeurs nulles

Comme mentionné précédemment, il est possible d'avoir un volume nul, auquel cas l'enregistrement est ignoré. Cependant, il est aussi possible d'avoir un prix nul, ce qui n'a aucun sens. Un prix nul ne signifie pas une valeur `< 0.00x`, mais bien `0`. La solution pour ce cas est la même.

#### Nettoyage de la colonne `last`

La colonne `last` des tables lues depuis les fichiers de données contenait des lettres et des parenthèses. Un simple traitement par expression régulière (regex) a été appliqué pour ne garder que les caractères représentant le nombre voulu.

### Optimisations

#### Mémoire

Afin de pouvoir s'insérer dans l'espace mémoire CRI de 32 Go, il a fallu enlever les données inutiles. Une donnée inutile est une donnée qui n'est utilisée, majoritairement, qu'à l'étape du calcul d'une autre. Cette donnée ne nécessite pas vraiment d'être stockée, surtout si elle n'est pas utilisée pour l'affichage. Une telle donnée est la table `stocks`. Il faut mentionner que l'intégralité des données `stocks` a été quand même utilisée pour l'indexation de la table `daystocks`. Cependant, dans la table `stocks`, une seule combinaison unique de jour, entreprise, prix et volume a été indexée. Cela a permis de retirer environ 73 % des données initialement indexées dans `stocks`. Il faut préciser que ces 73 % concernent seulement les données valides de `stocks`. Une donnée est considérée valide si le prix ou le volume n'est pas nul. Ces 73 % représentaient un peu plus de 114 millions d'enregistrements. Cela n'a pas affecté `daystocks` car, comme mentionné précédemment, `daystocks` est calculé à partir d'un dataframe total contenant les données valides de `stocks` pour les jours respectifs. Cela nous a permis de nous insérer dans l'espace mémoire de 32 Go du CRI et même d'avoir 4 Go de réserve.

Ainsi, on a:

| Dossier     | Taille (Go) |
| ----------- | ----------- |
| timescaledb | 22          |
| data        | 6           |

#### Multiprocessing

Les opérations d'I/O sont très coûteuses en termes de temps. Cela peut ne pas se ressentir avec quelques fichiers, mais avec **271325** fichiers, ce n'est plus une blague. Une solution à ce problème est d'utiliser le module Python `multiprocessing`, qui permet d'utiliser plusieurs cœurs du processeur pour lire un lot de fichiers et effectuer les mêmes opérations sur un lot plutôt que sur chaque fichier individuellement.

Le nombre de cœurs choisis dépend de votre processeur. En effet, le multiple de deux le plus proche (inférieur au nombre total de cœurs) sera choisi. Par exemple, si votre processeur a 42 cœurs, 40 cœurs seront utilisés.

Pour simplifier, chaque cœur traite tous les fichiers d'une journée. Ainsi, un lot de fichiers correspond à tous les fichiers d'une période de `nombre_de_coeurs` jours dans une année donnée. Par exemple, si 16 cœurs sont utilisés, alors tous les fichiers de 16 jours spécifiques dans une année X seront lus, et des opérations seront appliquées sur un DataFrame commun.

L'idée d'appliquer les mêmes opérations sur un lot de fichiers plutôt que sur chacun individuellement s'inspire de NumPy et de sa façon de fonctionner. Cela nous a permis de réduire de manière significative le temps d'exécution total de l'analyseur.

Quelques statistiques réalisées avec un **Intel i5 13600k** (20 cœurs, donc 18 cœurs utilisés):

| Métrique              | Valeurs                              |
| --------------------- | ------------------------------------ |
| Temps total           | 5813 secondes (~ 1 heure 37 minutes) |
| Temps moyen par année | 1163 secondes (~ 19 minutes)         |

#### Identifiant de l'entreprise (Company ID)

Une approche naïve pour attribuer un ID à une entreprise non enregistrée dans la base de données serait tout d'abord de vérifier qu'elle n'y est pas déjà, puis de récupérer le prochain ID de la séquence pour l'attribuer.

Une optimisation simple effectuée est la suivante:

1. Récupérer dès le début de l'indexation d'un lot de fichiers le prochain ID d'entreprise.
2. Pour chaque entreprise, vérifier si elle existe déjà.
   - Si elle existe, utiliser son ID.
   - Sinon, utiliser le prochain ID d'entreprise (sauvegardé dans une variable) puis l'incrémenter.

Cela réduit presque de moitié le nombre de requêtes SQL effectuées lors de l'indexation des entreprises dans la table `companies`.

De plus, pour les prochaines opérations d'indexation, notamment dans les tables `stocks` et `daystocks`, un dictionnaire contenant les symboles et les ID de chaque entreprise est passé pour éviter de refaire des requêtes SQL. Cela est valide pour chaque lot de fichiers.

#### Une seule requête SQL par lot

Comme mentionné précédemment, un ensemble d'opérations est appliqué sur un DataFrame commun. Effectuer une opération SQL pour chaque enregistrement risque d'être très coûteux en termes de temps et de ressources. Ainsi, les requêtes SQL ne sont exécutées qu'au dernier moment possible, sous la forme d'une seule requête regroupant l'ensemble des données à indexer.

#### Ajout des colonnes mean et std pour la table daystocks

Afin d'éviter des calculs coûteux lors de l'affichage de graphes et donc d'être plus rapide, la moyenne et la variance des ventes pour chaque jour sont calculées avant d'indexer les données dans `daystocks`. Ce pré-calcul n'est pas très coûteux car il y a un accès direct à la dataframe lors de l'indexation dans `daystocks`.

## DASHBOARD

Les requêtes SQL pouvant être très coûteuses et prendre du temps, nous avons ajouté des animations de chargement pour montrer à l'utilisateur que ce n'est pas une erreur mais bien le chargement des données et aussi pour améliorer l'expérience de ce dernier sur le Dashboard.

### Affichage des données

#### Données Brutes

**Tableau :** La première vue du dashboard présente un tableau qui affiche toutes les données de manière brute, permettant aux utilisateurs de visualiser et d'analyser l'ensemble des informations financières sans filtrage ni modification.

**Requêtes :** Il semble pertinent de laisser la vue pour l'exécution de requêtes afin que l'utilisateur puisse interroger la base de données pour comprendre comment elle est structurée et mieux comprendre le résultat des graphiques.

#### Graphiques

**Graphiques d'actions :** Visualisations des prix des actions avec des options pour afficher les graphiques en chandeliers ou en lignes, y compris avec échelle logarithmique, pour adapter l'analyse aux besoins spécifiques. On peut aussi afficher plusieurs actions et ainsi superposer les courbes pour les comparer.

**Bandes de Bollinger :** Graphique interactif montrant les Bandes de Bollinger, fournissant des indicateurs de volatilité qui peuvent aider à prendre des décisions d'achat ou de vente. Pour une meilleure visualisation, les bandes de Bollinger ont été affichées avec des bandes grises transparentes pour visualiser d'un coup d'œil les informations importantes.

### Fonctionanlité bonus

**Top 5 des actions par volume :** Affiche les cinq principales actions en fonction du volume échangé sur une période sélectionnée, permettant de voir rapidement les actions les plus actives et certaines données relatives à celles-ci.

