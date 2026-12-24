# Measurements

Everything here can be repeated with the scripts in `scripts/`. Numbers that turned out worse than hoped are left in on purpose.

## Which goal does a sentence mean?

The start page has to know that "Unser Wasserhahn tropft" means *Find a tradesperson: plumber*. Three ways were compared
(`scripts/evaluate_goals.py`): plain word search over the catalog, a small linear model over words and groups of letters
(`reachpilot/intent.py`, learns from about 1,000 example sentences and 3,500 words in half a second), and Llama 3.1 8B on a laptop
GPU, which gets the full list of goals and must answer with names from it.

LLAMATABLE

What I learned on the way:

- My first test was too kind. On 60 sentences I had written myself, the small model got 93 %. Sentences written by Llama 3.1 brought it down to
  41 %. Part of that was the test: Llama's own labels were often only one of several right answers. After correcting the labels by hand it was
  68 %, and the rest were wordings I had not thought of ("make our company better known", "become more efficient").
- Ignoring words that stand in every request ("I am looking for", "near me", names of cities) and adding such general wordings closed most
  of the gap. The number that counts is the last table: sentences nobody had looked at before the model was finished.
- Adding made-up sentence frames to the training data ("I need help with …") did not help.

