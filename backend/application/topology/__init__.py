"""The data-flow map of a viewer's servers: who sends events to whom, how, and how far an event gets.

- `graph`: the nodes (managed servers, the remote MISPs they link to, organisations that sync through sync users) and
  one edge per direction of data flow, carrying the mechanisms behind it (a push, a pull, an inferred sync user)
- `flow`: where an event published on a server ends up, hop by hop, following MISP's sync rules
- `findings`: what the map points out by itself (servers cut off by broken links, sharing groups that can't reach a
  server they list)

Everything here works on plain data: the snapshots, connection status and health issues are read by
`models/topology.py`."""
