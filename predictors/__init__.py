"""Patrick, Matthew and Clayton: the three prediction agents.

Each agent makes an independent, timestamped, falsifiable prediction through a
provider-independent model interface, the predictions are locked in an
append-only ledger before anyone sees the others, the agents vote for the
strongest of the other two, Taylor breaks ties and places a simulated paper
trade, and after the outcome each agent reviews its own call.

Nothing here places real trades or calls a paid API. The default provider is
MockProvider (free, deterministic); OllamaProvider talks to a local model.
"""
