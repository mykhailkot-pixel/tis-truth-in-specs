# TIS Graph Visualizer (Experimental)

This standalone Tkinter application visualizes the dependency graph produced by
TIS. It does not import TIS Python modules or build dependencies itself. On
refresh, it runs the TIS command-line JSON interface:

```text
tis build_dependencies --json
```

The JSON response is consumed from stdout; TIS diagnostics remain on stderr.
`build_dependencies` still updates the project's registry, section snapshot,
and `.tis/dependency_graph.json`.

Run it from the repository root:

```powershell
python -m tools.tis_graph_visualizer --project C:\path\to\tis-project
```

Use `--tis-command` if the TIS executable is not named `tis`, and `--timeout`
to change the command timeout. The interface shows dependency arrows from a
specification to each specification it imports. Cyclic nodes are highlighted;
unresolved and ambiguous imports are listed below the graph.
