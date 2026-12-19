"""
Task Planner: Decomposes objectives into DAG and executable Cells with acceptance contracts.
Includes PathGuard ensuring sandbox/tool operations never escape repo boundaries.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from .config import BudgetsConfig
from ..security.sandbox import PathViolation, resolve_in_root


class PathGuardViolation(Exception):
    """Raised when an agent attempts to access or modify paths outside repo root."""


def in_scope(root: Path | str, target: Path | str, mode: str = "read") -> bool:
    """Verifies target path is strictly within root directory via security.sandbox."""
    try:
        resolve_in_root(root, target, mode=mode, allow_absolute_inside=True)  # type: ignore[arg-type]
        return True
    except PathViolation:
        return False


def assert_path_in_scope(root: Path | str, target: Path | str, mode: str = "read") -> Path:
    try:
        return resolve_in_root(root, target, mode=mode, allow_absolute_inside=True)  # type: ignore[arg-type]
    except PathViolation as v:
        raise PathGuardViolation(str(v)) from v


@dataclass
class SwarmCell:
    cell_id: str
    run_id: str
    title: str
    difficulty: float = 0.5
    verifiable: bool = True
    write_set: List[str] = field(default_factory=list)
    acceptance_tests: List[str] = field(default_factory=list)
    contract: Dict[str, Any] = field(default_factory=dict)
    state: str = "PENDING"
    token_cap: int = BudgetsConfig().cell_tokens


def build_execution_brief(
    synthesis_approach: Dict[str, Any],
    *,
    premortem_risks: Optional[List[str]] = None,
    critiques: Optional[List[Dict[str, Any]]] = None,
    constraints: Optional[List[str]] = None,
    max_chars: int = 2400,
) -> Dict[str, Any]:
    """Package deliberation outputs (synthesis, pre-mortem risks, high critiques) for build agents."""
    summary = str(synthesis_approach.get("synthesis_summary") or "").strip()
    risks = [str(r).strip() for r in (premortem_risks or []) if str(r).strip()][:6]

    high_crits: List[Dict[str, str]] = []
    for c in (critiques or []):
        sev = str(c.get("severity") or "").lower()
        if sev not in ("high", "blocker", "medium"):
            continue
        obj = str(c.get("objection") or "").strip()
        if not obj or obj.startswith("```"):
            continue
        entry: Dict[str, str] = {"severity": sev, "objection": obj[:260]}
        fix = str(c.get("fix") or "").strip()
        if fix:
            entry["fix"] = fix[:180]
        cex = str(c.get("counterexample") or "").strip()
        if cex:
            entry["counterexample"] = cex[:180]
        high_crits.append(entry)
    # Prioritize blocker/high before medium, cap at 5 items to keep prompts lean.
    sev_rank = {"blocker": 0, "high": 1, "medium": 2}
    high_crits.sort(key=lambda x: sev_rank.get(x["severity"], 3))
    high_crits = high_crits[:5]

    default_constraints = {"Must be verifiable and modular"}
    clean_constraints = [
        str(x).strip()
        for x in (constraints or [])
        if str(x).strip() and str(x).strip() not in default_constraints
    ][:8]

    sections: List[str] = []
    if summary:
        sections.append(f"Selected architecture synthesis:\n{summary[:900]}")
    if risks:
        sections.append("Mandatory risk invariants to prevent:\n" + "\n".join(f"- {r}" for r in risks))
    if high_crits:
        crit_lines: List[str] = []
        for item in high_crits:
            line = f"- [{item['severity'].upper()}] {item['objection']}"
            if item.get("counterexample"):
                line += f" (Counterexample: {item['counterexample']})"
            if item.get("fix"):
                line += f" | Fix: {item['fix']}"
            crit_lines.append(line)
        sections.append("Key adversarial findings to satisfy:\n" + "\n".join(crit_lines))
    if clean_constraints:
        sections.append("Active constraints:\n" + "\n".join(f"- {c}" for c in clean_constraints))

    rendered = "\n\n".join(sections).strip()[:max_chars]
    return {
        "summary": summary[:900],
        "premortem_risks": risks,
        "high_critiques": high_crits,
        "constraints": clean_constraints,
        "rendered": rendered,
    }


class TaskPlanner:
    def __init__(self, root_path: str | Path) -> None:
        self.root = Path(root_path).resolve()

    def discover_repo_targets(self, max_files: int = 8) -> List[str]:
        """Scan self.root for candidate source files (skipping .git, node_modules, .venv)."""
        skip = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", ".pytest_cache"}
        found: List[str] = []
        if not self.root.is_dir():
            return found
        for p in sorted(self.root.rglob("*")):
            if any(part in skip for part in p.parts):
                continue
            if p.is_file() and p.suffix in (".py", ".ts", ".tsx") and not p.name.startswith("test_"):
                rel = p.relative_to(self.root).as_posix()
                found.append(rel)
                if len(found) >= max_files:
                    break
        return found

    def plan_cells_from_synthesis(
        self,
        run_id: str,
        goal: str,
        synthesis_approach: Dict[str, Any],
        target_files: Optional[List[str]] = None,
        *,
        premortem_risks: Optional[List[str]] = None,
        critiques: Optional[List[Dict[str, Any]]] = None,
        constraints: Optional[List[str]] = None,
    ) -> List[SwarmCell]:
        """Creates non-overlapping cells carrying deliberation synthesis, risks, and critiques."""
        files = list(target_files or [])
        if not files:
            synth_targets = synthesis_approach.get("target_files")
            if isinstance(synth_targets, list) and synth_targets:
                files = [str(f) for f in synth_targets]
        if not files:
            files = self.discover_repo_targets(max_files=4)
        if not files:
            files = ["solution.py"]
        cells: List[SwarmCell] = []

        exec_brief = build_execution_brief(
            synthesis_approach,
            premortem_risks=premortem_risks,
            critiques=critiques,
            constraints=constraints,
        )

        for f in files:
            assert_path_in_scope(self.root, f)

        for idx, file_path in enumerate(files):
            cell_id = f"c_{idx + 1}"
            title = f"Implement verified changes in {file_path}"
            cell = SwarmCell(
                cell_id=cell_id,
                run_id=run_id,
                title=title,
                difficulty=0.5,
                verifiable=True,
                write_set=[file_path],
                acceptance_tests=[f"test_contract_{cell_id}_acceptance"],
                contract={
                    "cell_id": cell_id,
                    "title": title,
                    "write_set": [file_path],
                    "interface": f"Updates to {file_path}",
                    "acceptance_tests": [f"test_contract_{cell_id}_acceptance"],
                    "execution_brief": exec_brief["rendered"],
                    "invariants": exec_brief["premortem_risks"],
                    "critiques": exec_brief["high_critiques"],
                },
            )
            cells.append(cell)

        return cells

def validate_dag_acyclic(nodes: Any, edges: Any) -> bool:
    """Validates if the given DAG is acyclic using topological sort (Kahn's algorithm)."""
    node_ids: List[str] = []
    for n in nodes:
        if isinstance(n, dict):
            node_ids.append(str(n.get("id", "")))
        else:
            node_ids.append(str(n))
            
    norm_edges: List[Tuple[str, str]] = []
    for e in edges:
        if isinstance(e, dict):
            u = e.get("from") or e.get("source") or e.get("u")
            v = e.get("to") or e.get("target") or e.get("v")
            if u is not None and v is not None:
                norm_edges.append((str(u), str(v)))
        elif isinstance(e, (list, tuple)) and len(e) >= 2:
            norm_edges.append((str(e[0]), str(e[1])))

    in_degree = {n: 0 for n in node_ids}
    adj: Dict[str, List[str]] = {n: [] for n in node_ids}
    for u, v in norm_edges:
        if u not in in_degree or v not in in_degree:
            continue
        adj[u].append(v)
        in_degree[v] += 1
        
    queue = [n for n in node_ids if in_degree[n] == 0]
    visited = 0
    
    while queue:
        u = queue.pop(0)
        visited += 1
        for v in adj[u]:
            in_degree[v] -= 1
            if in_degree[v] == 0:
                queue.append(v)
                
    return visited == len(node_ids)

def apply_plan_edits(current_dag: Dict[str, Any], edits: Dict[str, Any]) -> Dict[str, Any]:
    """
    Applies edits to the current DAG, validating acyclicity.
    current_dag: {"nodes": [...], "edges": [(u, v), ...]}
    edits: {"add_nodes": [...], "remove_nodes": [...], "add_edges": [...], "remove_edges": [...]}
    """
    nodes = set(current_dag.get("nodes", []))
    edges = set(current_dag.get("edges", []))
    
    # Remove
    for n in edits.get("remove_nodes", []):
        nodes.discard(n)
        # implicitly remove edges
        edges = {e for e in edges if e[0] != n and e[1] != n}
        
    for e in edits.get("remove_edges", []):
        edges.discard(tuple(e))
        
    # Add
    for n in edits.get("add_nodes", []):
        nodes.add(n)
        
    for e in edits.get("add_edges", []):
        edges.add(tuple(e))
        
    nodes_list = list(nodes)
    edges_list = list(edges)
    
    if not validate_dag_acyclic(nodes_list, edges_list):
        raise ValueError("Edits would create a cycle in the DAG")
        
    return {"nodes": nodes_list, "edges": edges_list}

def rewire_dependencies(dag: Any, deleted_task_id: str) -> Any:
    """Handles dependency rewiring when a task is deleted (parents connect to children)."""
    if isinstance(dag, list):
        deleted_node = next((n for n in dag if isinstance(n, dict) and n.get("id") == deleted_task_id), None)
        parents = deleted_node.get("deps", []) if deleted_node else []
        
        rewired_list = []
        for n in dag:
            if isinstance(n, dict) and n.get("id") == deleted_task_id:
                continue
            if isinstance(n, dict):
                new_deps = []
                for dep in n.get("deps", []):
                    if dep == deleted_task_id:
                        new_deps.extend(parents)
                    else:
                        new_deps.append(dep)
                # Deduplicate preserving order
                seen = set()
                dedup_deps = [d for d in new_deps if not (d in seen or seen.add(d))]
                node_copy = dict(n)
                node_copy["deps"] = dedup_deps
                rewired_list.append(node_copy)
            else:
                rewired_list.append(n)
        return rewired_list

    edges = dag.get("edges", [])
    parents = [e[0] for e in edges if e[1] == deleted_task_id]
    children = [e[1] for e in edges if e[0] == deleted_task_id]
    
    # Remove old edges involving deleted task
    new_edges = [e for e in edges if e[0] != deleted_task_id and e[1] != deleted_task_id]
    
    # Rewire parents to children
    for p in parents:
        for c in children:
            if (p, c) not in new_edges:
                new_edges.append((p, c))
                
    nodes = [n for n in dag.get("nodes", []) if n != deleted_task_id]
    
    return {"nodes": nodes, "edges": new_edges}
