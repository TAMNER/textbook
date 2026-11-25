"""Tooling for an agent-maintained wiki whose spine is a tree of learning outcomes.

The vault is a directory of markdown notes; this package reads and checks it.
Every command takes the vault root as a parameter. Nothing here knows which
subject the vault holds: the taxonomy that is loaded into a vault supplies the
labels, the ids, and the outcome statements. See ``docs/ARCHITECTURE.md``
for why each rule exists.
"""
