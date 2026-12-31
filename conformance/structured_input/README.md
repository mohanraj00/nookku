# Structured input cases

The case in `scenarios.json` gives the canonical inputs, input types and replies of the toy shop script. The expected values come from the contract and the toy shop behavior, with no read of the output of the entry. The test also uses a config without the input declaration, then saves and replays the script. The replay must keep the same input types and replies and have an intact seal.
