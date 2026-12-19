"""
AST-based Python Mutation Gate (WP-15 / §9.5).
Generates single-point semantic mutants and verifies whether acceptance tests kill them.
Tests that kill 0 mutants are quarantined as non-discriminating.
"""
from __future__ import annotations
import ast
import copy
from dataclasses import dataclass
from typing import Callable, List, Tuple


@dataclass
class MutantResult:
    mutant_id: str
    description: str
    killed: bool


@dataclass
class MutationGateResult:
    total_mutants: int
    killed_mutants: int
    mutation_score: float
    quarantined_tests: List[str]
    passed: bool


class _SingleMutator(ast.NodeTransformer):
    """Applies exactly one AST mutation at target_index."""

    def __init__(self, target_index: int, *, include_return_none: bool = False) -> None:
        self.target_index = target_index
        self.include_return_none = include_return_none
        self.seen = 0
        self.applied_desc = ""

    def _hit(self, desc: str) -> bool:
        idx = self.seen
        self.seen += 1
        if idx == self.target_index:
            self.applied_desc = desc
            return True
        return False

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.Add) and self._hit("Add->Sub"):
            node.op = ast.Sub()
        elif isinstance(node.op, ast.Sub) and self._hit("Sub->Add"):
            node.op = ast.Add()
        elif isinstance(node.op, ast.Mult) and self._hit("Mult->Add"):
            node.op = ast.Add()
        return node

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        if node.ops:
            op = node.ops[0]
            if isinstance(op, ast.Eq) and self._hit("Eq->NotEq"):
                node.ops[0] = ast.NotEq()
            elif isinstance(op, ast.NotEq) and self._hit("NotEq->Eq"):
                node.ops[0] = ast.Eq()
            elif isinstance(op, ast.Lt) and self._hit("Lt->GtE"):
                node.ops[0] = ast.GtE()
            elif isinstance(op, ast.Gt) and self._hit("Gt->LtE"):
                node.ops[0] = ast.LtE()
            elif isinstance(op, ast.LtE) and self._hit("LtE->Lt"):
                node.ops[0] = ast.Lt()
            elif isinstance(op, ast.GtE) and self._hit("GtE->Gt"):
                node.ops[0] = ast.Gt()
            elif isinstance(op, ast.Is) and self._hit("Is->IsNot"):
                node.ops[0] = ast.IsNot()
            elif isinstance(op, ast.IsNot) and self._hit("IsNot->Is"):
                node.ops[0] = ast.Is()
        return node

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.And) and self._hit("And->Or"):
            node.op = ast.Or()
        elif isinstance(node.op, ast.Or) and self._hit("Or->And"):
            node.op = ast.And()
        return node

    def visit_Return(self, node: ast.Return) -> ast.AST:
        self.generic_visit(node)
        if (
            self.include_return_none
            and node.value is not None
            and not (isinstance(node.value, ast.Constant) and node.value.value is None)
            and self._hit("Return->None")
        ):
            node.value = ast.copy_location(ast.Constant(value=None), node.value)
        return node

    def visit_Try(self, node: ast.Try) -> ast.AST:
        self.generic_visit(node)
        if node.finalbody and self._hit("DropFinallyCleanup"):
            node.finalbody = [ast.copy_location(ast.Pass(), node.finalbody[0])]
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, bool) and self._hit(f"Bool:{node.value}->{not node.value}"):
            return ast.copy_location(ast.Constant(value=not node.value), node)
        return node


def generate_mutants(
    source_code: str,
    max_mutants: int = 12,
    *,
    include_return_none: bool = False,
) -> List[Tuple[str, str]]:
    """Return list of (description, mutated_source) for a Python module."""
    tree = ast.parse(source_code)
    counter = _SingleMutator(-1, include_return_none=include_return_none)
    counter.visit(copy.deepcopy(tree))
    total_sites = min(counter.seen, max_mutants)

    mutants: List[Tuple[str, str]] = []
    for idx in range(total_sites):
        m_tree = copy.deepcopy(tree)
        mut = _SingleMutator(idx, include_return_none=include_return_none)
        m_tree = mut.visit(m_tree)
        ast.fix_missing_locations(m_tree)
        try:
            mutants.append((mut.applied_desc, ast.unparse(m_tree)))
        except Exception:
            continue
    return mutants


def run_mutation_gate(
    source_code: str,
    tests: List[Tuple[str, str]],
    runner: Callable[[str, str], bool],
    *,
    min_score: float = 0.5,
    max_mutants: int = 10,
) -> MutationGateResult:
    """
    Runs each test against mutants of `source_code`.
    `runner(candidate_code, test_code)` must return True if test passes, False if test fails (mutant killed).
    """
    mutants = generate_mutants(source_code, max_mutants=max_mutants)
    if not mutants or not tests:
        return MutationGateResult(
            total_mutants=len(mutants),
            killed_mutants=0,
            mutation_score=0.0 if mutants else 1.0,
            quarantined_tests=[name for name, _ in tests] if mutants else [],
            passed=(len(mutants) == 0),
        )

    killed_any: set[int] = set()
    quarantined: List[str] = []

    run_batch_fn = getattr(runner, "run_batch", None)
    if callable(run_batch_fn):
        variants = [source_code] + [m_code for _desc, m_code in mutants]
        test_codes = [t_code for _name, t_code in tests]
        matrix = run_batch_fn(variants, test_codes)
        clean_row = matrix[0] if matrix else [False] * len(tests)
        for t_idx, (test_name, _test_code) in enumerate(tests):
            if t_idx >= len(clean_row) or not clean_row[t_idx]:
                quarantined.append(test_name)
                continue
            kills_by_test = 0
            for m_idx in range(len(mutants)):
                m_row = matrix[1 + m_idx] if (1 + m_idx) < len(matrix) else []
                passed_on_mutant = m_row[t_idx] if t_idx < len(m_row) else False
                if not passed_on_mutant:
                    kills_by_test += 1
                    killed_any.add(m_idx)
            if kills_by_test == 0:
                quarantined.append(test_name)
    else:
        for test_name, test_code in tests:
            kills_by_test = 0
            # First confirm test passes on clean code
            if not runner(source_code, test_code):
                quarantined.append(test_name)
                continue
            for m_idx, (_desc, m_code) in enumerate(mutants):
                if not runner(m_code, test_code):
                    kills_by_test += 1
                    killed_any.add(m_idx)
            if kills_by_test == 0:
                quarantined.append(test_name)

    score = len(killed_any) / len(mutants)
    return MutationGateResult(
        total_mutants=len(mutants),
        killed_mutants=len(killed_any),
        mutation_score=round(score, 4),
        quarantined_tests=quarantined,
        passed=(score >= min_score and len(quarantined) < len(tests)),
    )
