"""Bateman decay solvers.

The upstream PyTorchBatemanSolver is kept for reference. It evaluates
exp(A*t) with torch.matrix_exp and rescales matrix columns whose decay
parameter exceeds 80; that scaling distorts short-lived daughters that are
in equilibrium with long-lived parents (e.g. Rh-106 from Ru-106).

ExactBatemanSolver implements the same interface but solves the Bateman
equations analytically along the acyclic decay network, and adds constant
production support for irradiation periods.
"""

import math

import torch

from slayer.parser import parse_decay_library


class PyTorchBatemanSolver:
    def __init__(self, za_tensor, decay_properties, branching_matrix):
        self.za_tensor = za_tensor
        self.num_nuclides = len(za_tensor)
        self.za_to_idx = {za.item(): i for i, za in enumerate(za_tensor)}

        self.lambdas = decay_properties[:, 1].to(dtype=torch.float64)
        self.branching_matrix = branching_matrix.to(dtype=torch.float64)

        loss_matrix = torch.diag(-self.lambdas)
        production_matrix = self.branching_matrix * self.lambdas.unsqueeze(0)
        self.A_global = loss_matrix + production_matrix

    def _get_active_submatrix(self, initial_inventory):
        active_indices = set()
        queue = []
        for za in initial_inventory:
            if za in self.za_to_idx:
                queue.append(self.za_to_idx[za])

        while queue:
            current_idx = queue.pop(0)
            if current_idx in active_indices:
                continue
            active_indices.add(current_idx)
            daughters = torch.where(self.branching_matrix[:, current_idx] > 0)[0]
            for d in daughters.tolist():
                if d not in active_indices:
                    queue.append(d)

        return sorted(active_indices)

    def solve(self, initial_inventory, time_seconds, device='cpu'):
        active_idxs = self._get_active_submatrix(initial_inventory)
        if not active_idxs:
            return {}

        sub_A = self.A_global[active_idxs][:, active_idxs].to(device=device)
        n_sub = len(active_idxs)
        N0 = torch.zeros((n_sub, 1), dtype=torch.float64, device=device)

        sub_za_to_idx = {
            self.za_tensor[g].item(): s
            for s, g in enumerate(active_idxs)
        }
        for za, quantity in initial_inventory.items():
            if za in sub_za_to_idx:
                N0[sub_za_to_idx[za], 0] = quantity

        scaled_A = sub_A * float(time_seconds)
        diags = torch.abs(torch.diag(scaled_A))

        max_exp = 80.0
        safe_diags = diags.clamp(min=1e-15)
        scale_factors = torch.where(diags > max_exp, max_exp / safe_diags,
                                    torch.ones_like(diags))
        scaled_A = scaled_A * scale_factors.unsqueeze(0)

        print(f"Computing matrix exponential for a {n_sub}x{n_sub} sub-matrix...", flush=True)

        exp_At = torch.matrix_exp(scaled_A.cpu()).to(device)
        Nt = torch.mm(exp_At, N0)

        final_inventory = {}
        for sub_idx, global_idx in enumerate(active_idxs):
            atoms = Nt[sub_idx, 0].item()
            if atoms >= 1.0:
                za_code = self.za_tensor[global_idx].item()
                final_inventory[za_code] = atoms

        return final_inventory


class ExactBatemanSolver:
    """Analytic Bateman solver for an acyclic decay network.

    branching_matrix[daughter_idx, parent_idx] is the branching fraction to
    the daughter. For a given time scale, decay constants with lambda*t below
    DECAY_THRESHOLD are treated as stable to avoid cancellation when
    evaluating (1 - exp(-lambda*t)).
    """

    DECAY_THRESHOLD = 1.0e-8
    RATE_RTOL = 1.0e-10
    EXP_UNDERFLOW = 745.0

    def __init__(self, za_tensor, decay_properties, branching_matrix):
        self.zas = [int(z) for z in za_tensor.tolist()]
        self.za_to_idx = {za: i for i, za in enumerate(self.zas)}
        self.n = len(self.zas)
        self.half_life = [float(x) for x in decay_properties[:, 0].tolist()]
        self.lambdas = [float(x) for x in decay_properties[:, 1].tolist()]

        self.self_branch = [0.0] * self.n
        self.children = [[] for _ in range(self.n)]
        self.edges = []
        nz = torch.nonzero(branching_matrix > 0, as_tuple=False)
        for d, p in nz.tolist():
            bf = float(branching_matrix[d, p].item())
            if d == p:
                self.self_branch[p] += bf
            else:
                self.edges.append((p, d, bf))
                self.children[p].append((d, bf))

        self.topo = self._topological_order()

        self._decay_active = [0.0] * self.n
        self._loss_lam = [0.0] * self.n
        self._class_of = [0] * self.n
        self._class_lam = [0.0]
        self._parents = [[] for _ in range(self.n)]

    def _topological_order(self):
        indeg = [0] * self.n
        for p, d, _bf in self.edges:
            indeg[d] += 1
        queue = [i for i in range(self.n) if indeg[i] == 0]
        order = []
        head = 0
        while head < len(queue):
            p = queue[head]
            head += 1
            order.append(p)
            for d, _bf in self.children[p]:
                indeg[d] -= 1
                if indeg[d] == 0:
                    queue.append(d)
        if len(order) != self.n:
            raise RuntimeError(
                "Decay network contains a cycle; exact Bateman DAG solver "
                "cannot be applied.")
        return order

    def _prepare(self, time_scale):
        for i in range(self.n):
            lam = self.lambdas[i]
            active = lam if lam > 0.0 and lam * time_scale >= self.DECAY_THRESHOLD else 0.0
            self._decay_active[i] = active
            self._loss_lam[i] = active * (1.0 - min(self.self_branch[i], 1.0))

        rate_items = sorted(
            (self._loss_lam[i], i) for i in range(self.n) if self._loss_lam[i] > 0.0)
        self._class_of = [0] * self.n
        self._class_lam = [0.0]
        last_class = 0
        for lam, i in rate_items:
            if last_class > 0:
                ref = self._class_lam[last_class]
                if abs(lam - ref) <= self.RATE_RTOL * max(lam, ref):
                    self._class_of[i] = last_class
                    continue
            self._class_lam.append(lam)
            last_class = len(self._class_lam) - 1
            self._class_of[i] = last_class

        self._parents = [[] for _ in range(self.n)]
        for p, d, bf in self.edges:
            if self._decay_active[p] > 0.0:
                self._parents[d].append((p, self._decay_active[p] * bf))

    @staticmethod
    def _add_term(target, cls, degree, value):
        poly = target.get(cls)
        if poly is None:
            poly = []
            target[cls] = poly
        while len(poly) <= degree:
            poly.append(0.0)
        poly[degree] += value

    def _reachable(self, seeds):
        seen = set(seeds)
        stack = list(seeds)
        while stack:
            p = stack.pop()
            if self._decay_active[p] <= 0.0:
                continue
            for d, _bf in self.children[p]:
                if d not in seen:
                    seen.add(d)
                    stack.append(d)
        return seen

    def _build_terms(self, production, initial, time_scale):
        self._prepare(time_scale)
        seeds = [i for i in range(self.n)
                 if production.get(i, 0.0) != 0.0 or initial.get(i, 0.0) != 0.0]
        if not seeds:
            return {}
        reachable = self._reachable(seeds)

        terms = {}
        for i in self.topo:
            if i not in reachable:
                continue

            forcing = {}
            r_i = production.get(i, 0.0)
            if r_i != 0.0:
                self._add_term(forcing, 0, 0, r_i)
            for p, rate in self._parents[i]:
                p_terms = terms.get(p)
                if not p_terms:
                    continue
                for cls, poly in p_terms.items():
                    for m, coeff in enumerate(poly):
                        if coeff != 0.0:
                            self._add_term(forcing, cls, m, rate * coeff)

            node_terms = {}
            li = self._loss_lam[i]
            ci = self._class_of[i]
            for cls, poly in forcing.items():
                lk = self._class_lam[cls]
                if cls == ci:
                    for m, coeff in enumerate(poly):
                        if coeff != 0.0:
                            self._add_term(node_terms, ci, m + 1, coeff / (m + 1))
                    continue
                d = lk - li
                if abs(d) <= 1.0e-300 * max(abs(lk), abs(li), 1.0):
                    # Defensive fallback for an ungrouped degenerate rate.
                    for m, coeff in enumerate(poly):
                        if coeff != 0.0:
                            self._add_term(node_terms, ci, m + 1, coeff / (m + 1))
                    continue
                for m, coeff in enumerate(poly):
                    if coeff == 0.0:
                        continue
                    fact_m = math.factorial(m)
                    self._add_term(node_terms, ci, 0,
                                   coeff * fact_m / (d ** (m + 1)))
                    for j in range(m + 1):
                        coef = (-coeff * fact_m /
                                math.factorial(m - j) / (d ** (j + 1)))
                        self._add_term(node_terms, cls, m - j, coef)

            n0 = initial.get(i, 0.0)
            current = math.fsum(poly[0] for poly in node_terms.values() if poly)
            correction = n0 - current
            if correction != 0.0:
                self._add_term(node_terms, ci, 0, correction)
            terms[i] = node_terms

        return terms

    def _eval_node(self, node_terms, t):
        parts = []
        for cls, poly in node_terms.items():
            lam = self._class_lam[cls]
            lt = lam * t
            if lt > self.EXP_UNDERFLOW:
                continue
            ex = math.exp(-lt)
            value = 0.0
            for coeff in reversed(poly):
                value = value * t + coeff
            parts.append(value * ex)
        return math.fsum(parts)

    def solve(self, initial_inventory, time_seconds, device='cpu'):
        """Evolve an initial atom inventory for time_seconds (cooling)."""
        if time_seconds < 0.0:
            raise ValueError("time_seconds must be non-negative")
        initial = {}
        for za, atoms in initial_inventory.items():
            idx = self.za_to_idx.get(za)
            if idx is not None and atoms > 0.0:
                initial[idx] = float(atoms)
        if time_seconds == 0.0:
            return {self.zas[i]: v for i, v in initial.items()}
        if not initial:
            return {}

        terms = self._build_terms({}, initial, time_seconds)
        result = {}
        for i, node_terms in terms.items():
            atoms = self._eval_node(node_terms, time_seconds)
            if atoms > 0.0:
                result[self.zas[i]] = atoms
        return result

    def solve_time_series(self, initial_inventory, times, selected_za=None):
        """Evolve initial_inventory at multiple times, building terms once.

        Returns {za: [atoms at each time]}. If selected_za is provided, only
        those nuclides are returned; otherwise all reachable nuclides are.
        """
        times = [float(t) for t in times]
        if not times:
            return {}
        if any(t < 0.0 for t in times):
            raise ValueError("times must be non-negative")

        initial = {}
        for za, atoms in initial_inventory.items():
            idx = self.za_to_idx.get(za)
            if idx is not None and atoms > 0.0:
                initial[idx] = float(atoms)

        if selected_za is None:
            selected_indices = None
        else:
            selected_indices = [self.za_to_idx[za] for za in selected_za
                                if za in self.za_to_idx]

        max_time = max(times)
        if max_time == 0.0:
            if selected_indices is None:
                result = {}
                for i, atoms in initial.items():
                    result[self.zas[i]] = [atoms for _ in times]
                return result
            return {
                self.zas[i]: [initial.get(i, 0.0) for _ in times]
                for i in selected_indices
            }

        terms = self._build_terms({}, initial, max_time)
        if selected_indices is None:
            selected_indices = sorted(terms.keys())

        result = {}
        for i in selected_indices:
            node_terms = terms.get(i)
            if node_terms is None:
                values = [initial.get(i, 0.0) if t == 0.0 else 0.0 for t in times]
            else:
                values = [max(0.0, self._eval_node(node_terms, t)) for t in times]
            result[self.zas[i]] = values
        return result

    def solve_with_production(self, production_rates, time_seconds):
        """Build up and decay an inventory under constant production.

        production_rates maps ZA -> atoms/s over [0, time_seconds].
        """
        if time_seconds < 0.0:
            raise ValueError("time_seconds must be non-negative")
        if time_seconds == 0.0:
            return {}
        production = {}
        for za, rate in production_rates.items():
            idx = self.za_to_idx.get(za)
            if idx is not None and rate > 0.0:
                production[idx] = float(rate)
        if not production:
            return {}

        terms = self._build_terms(production, {}, time_seconds)
        result = {}
        for i, node_terms in terms.items():
            atoms = self._eval_node(node_terms, time_seconds)
            if atoms > 0.0:
                result[self.zas[i]] = atoms
        return result
