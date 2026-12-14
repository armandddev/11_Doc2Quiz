# Créer un QCM à partir de votre cours ✨

Doc2Quiz prépare une première série de questions à partir d'un support. Vous pouvez ensuite les relire, demander des ajustements et choisir comment utiliser le questionnaire.

## 1. Importer le support et choisir les paramètres

Sur la page du générateur :

1. Déposez un fichier **PDF** ou **Markdown (`.md`)** dans la zone d'import.
2. Choisissez le **niveau** : BUT, BTS, Licence ou École d'Ingénieur.
3. Sélectionnez le type de révision :
   - **Questions de cours** pour vérifier la compréhension des notions ;
   - **Exercices** pour appliquer une méthode ou une règle ;
   - **Les deux** pour varier les questions.
4. Cliquez sur **Générer le QCM**.

Pendant l'analyse, l'indicateur affiche un pourcentage et l'étape en cours :

1. **Lecture du document** : Doc2Quiz lit le support importé.
2. **Découpage en sections** : le contenu est organisé en parties pour préparer les questions.
3. **Génération des questions** : le QCM est créé à partir des sections détectées.

Le pourcentage évolue au fil de ces étapes. La durée dépend notamment du document et de la disponibilité du service.

> **Conseil :** Un support lisible et bien structuré aide l'IA à identifier les notions importantes. Pour un exercice, vérifiez tout particulièrement les données, les formules et le résultat attendu.

> **Si le résultat est vide ou peu adapté :** choisissez **Questions de cours** si le support présente surtout des notions ou des définitions. Le mode **Exercices** convient mieux si le cours décrit une méthode, une règle ou une situation à appliquer. L'IA ne doit pas inventer les informations absentes du support.

## 2. Relire et améliorer les questions

Les questions apparaissent une par une. Utilisez **Question précédente** et **Question suivante** pour parcourir le questionnaire.

Pour ajuster la question affichée, décrivez la modification souhaitée dans le champ prévu à cet effet, puis envoyez-la avec le bouton fléché. La question est actualisée : relisez-la avant de continuer. Par exemple :

- « Reformule l'énoncé avec des mots plus simples. »
- « Remplace le distracteur B par une erreur fréquente. »
- « Vérifie le calcul et corrige la réponse attendue. »

Lorsque vous arrivez à la dernière question, sélectionnez **Valider toutes les questions** pour afficher le récapitulatif.

## 3. Compléter le questionnaire

Dans le récapitulatif, vous pouvez demander des questions supplémentaires. Dans **Sections à approfondir**, choisissez une seule section ou plusieurs sections proposées : elles définissent les thèmes sur lesquels porteront les nouvelles questions. Cliquez ensuite sur **Ajouter des questions**. Si vous ne sélectionnez aucune section, Doc2Quiz peut approfondir toutes les sections disponibles.

![Bloc « Approfondir le QCM » avec plusieurs sections sélectionnées](../assets/appronfondir_qcm.png)

Relisez ensuite les nouvelles questions comme les précédentes.

## 4. Enregistrer, s'entraîner ou exporter

Avec un compte connecté, le QCM est conservé dans **Mon profil**. Les actions proposées après la génération dépendent du rôle associé à votre compte. Les enseignants disposent notamment d'outils de correction ; les étudiants peuvent consulter, exporter et utiliser le QCM pour s'entraîner.

Les formats d'export disponibles sont :

| Format | Utilisation |
|---|---|
| **PDF** | Lecture, impression ou partage d'un document. |
| **GIFT** | Import d'un questionnaire dans Moodle ou un outil compatible. |
| **XML** | Échange au format XML Moodle. |

> **Avant de partager un PDF :** l'export comporte les bonnes réponses et les retours associés. Vérifiez qu'il s'agit bien de la version que vous souhaitez transmettre.

### Corriger un QCM en tant qu'enseignant

![Zone de correction](../assets/correction.png)

Après avoir choisi **Exporter / Enregistrer le QCM**, l'espace enseignant permet de revoir et de corriger les questions :

1. Sélectionnez une question dans **Question à corriger** pour afficher son énoncé, ses options et la réponse proposée.
2. Dans **Corrections à appliquer**, indiquez les changements souhaités, une consigne par question. Par exemple : `Question 1 : la bonne réponse devrait être B.` Vous pouvez laisser une ligne vide pour une question que vous ne souhaitez pas modifier.
3. Cliquez sur **Corriger avec l'IA**, puis vérifiez les modifications affichées avant d'exporter le QCM.

La correction est proposée par l'IA à partir de vos consignes ; vérifiez en particulier la bonne réponse et les options avant de partager le questionnaire.

## Garder la main sur le résultat

La génération automatique est une aide à la préparation, pas une validation pédagogique. Relisez le contenu, vérifiez les réponses et retirez toute question ambiguë ou non couverte par le cours.

**Pour la suite :** [vous entraîner sur un QCM](03-entrainement.md) · [retrouver vos QCM dans votre profil](04-profil.md).

---

[← Retour au guide d'accueil](../introduction.md)
