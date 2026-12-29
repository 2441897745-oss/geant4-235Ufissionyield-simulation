#!/usr/bin/env python3
"""Atom number (or activity) vs time for selected nuclides after irradiation.

The inventory at the end of irradiation is calculated with the full fission
yield + ENDF decay network, then the selected nuclides are evolved with the
Bateman solver. Plot time starts at the end of irradiation and covers
cooling-time + measurement-time.

By default the output is the atom number of each nuclide. Use
``--quantity activity`` to output activity in Bq instead.

Selections:
  --chain NUCLIDE      one parent and all reachable daughters
  --mass A             all active nuclides with mass number A
  --nuclides N1 N2 ... arbitrary list of nuclides (also comma-separated)

Use --include-isomers to keep ENDF m1/m2 states separately (for example
--nuclides Xe-135 Xe-135m1 or --chain Xe-135m1).

Example:
  python3 decay_evolution/chain_activity.py \\
      --yield-file runs/maxwell_1e7/fission_yield.csv \\
      --endf data/endf/decay-version.VIII.1.tar.gz \\
      --irradiation-time "1.5 h" --cooling-time "10 min" \\
      --measurement-time "20 min" --fission-rate 520 \\
      --nuclides Sr-90 Cs-137 I-131 \\
      --out-dir runs/maxwell_1e7
"""

import argparse
import csv
import math
import os
import sys
import warnings

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

warnings.filterwarnings("ignore", message="Failed to initialize NumPy.*")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:  # pragma: no cover - depends on environment
    plt = None

from decay_evolution import (SECONDS_PER_YEAR, nuclide_label, parse_time,
                             read_yields)
from slayer.parser import parse_decay_library_with_info
from slayer.solver import ExactBatemanSolver
from slayer.nuclide import (name_to_state, encode_state_id, decode_state_id)


HUMAN_TIME_UNITS = (
    ('y', SECONDS_PER_YEAR),
    ('d', 86400.0),
    ('h', 3600.0),
    ('min', 60.0),
    ('s', 1.0),
    ('ms', 1.0e-3),
    ('us', 1.0e-6),
    ('ns', 1.0e-9),
)


def format_human_time(seconds):
    if seconds == 0.0:
        return "0 s"
    value = abs(seconds)
    unit_name, unit_value = HUMAN_TIME_UNITS[-1]
    for name, factor in HUMAN_TIME_UNITS:
        if value >= factor:
            unit_name, unit_value = name, factor
            break
    return f"{seconds / unit_value:.4g} {unit_name}"


def format_half_life(seconds):
    if seconds <= 0.0:
        return "stable"
    return format_human_time(seconds)


def safe_filename_label(text):
    result = []
    for ch in text:
        if ch.isalnum() or ch in ('-', '_', '.'):
            result.append(ch)
        else:
            result.append('_')
    return ''.join(result).strip('_') or 'chain'


def _key_sort(key, state_resolved):
    if state_resolved:
        za, state = decode_state_id(key)
        return za // 1000, za % 1000, state
    return key // 1000, key % 1000, 0


def _key_of(za, state, state_resolved):
    return encode_state_id(za, state) if state_resolved else za


def _label(key, state_resolved):
    return nuclide_label(key, state_resolved)


def collect_chain(solver, parent_key, state_resolved=False):
    idx = solver.za_to_idx.get(parent_key)
    if idx is None:
        raise ValueError(
            f"nuclide {_label(parent_key, state_resolved)} is not in ENDF decay library")
    seen = {idx}
    stack = [idx]
    while stack:
        p = stack.pop()
        for daughter, _branch in solver.children[p]:
            if daughter not in seen:
                seen.add(daughter)
                stack.append(daughter)
    return sorted((solver.zas[i] for i in seen),
                  key=lambda key: _key_sort(key, state_resolved))


def collect_selected_nuclides(solver, names, state_resolved=False):
    """Resolve an arbitrary list of nuclide names (including m1/m2) to keys."""
    selected = []
    seen = set()
    for raw in names:
        for token in str(raw).split(','):
            token = token.strip()
            if not token:
                continue
            try:
                za, state = name_to_state(token)
            except ValueError as e:
                raise ValueError(str(e))
            if state > 0 and not state_resolved:
                raise ValueError(
                    f"nuclide {token} is an isomer; add --include-isomers "
                    "to enable ENDF isomer states")
            key = _key_of(za, state, state_resolved)
            if key not in solver.za_to_idx:
                raise ValueError(
                    f"nuclide {token} ({_label(key, state_resolved)}) is not "
                    "in ENDF decay library")
            if key not in seen:
                seen.add(key)
                selected.append(key)
    if not selected:
        raise ValueError("no nuclides specified with --nuclides")
    return selected


def collect_mass_chain(solver, yields, mass_number, state_resolved=False):
    active = set()
    stack = []
    for za in yields:
        idx = solver.za_to_idx.get(_key_of(za, 0, state_resolved))
        if idx is not None:
            stack.append(idx)
    while stack:
        p = stack.pop()
        if p in active:
            continue
        active.add(p)
        for daughter, _branch in solver.children[p]:
            if daughter not in active:
                stack.append(daughter)
    selected = []
    for i in active:
        key = solver.zas[i]
        if state_resolved:
            za, _state = decode_state_id(key)
        else:
            za = key
        if za % 1000 == mass_number:
            selected.append(key)
    return sorted(selected, key=lambda key: _key_sort(key, state_resolved))


def build_time_grid(t_total, points, t_min=None, linear=False):
    if t_total <= 0.0:
        return [0.0]
    n = max(2, int(points))
    if linear:
        return [t_total * i / (n - 1) for i in range(n)]

    if t_min is None:
        t_min = min(1.0e-3, t_total / 1000.0)
    if t_min <= 0.0:
        t_min = t_total * 1.0e-12
    t_min = min(max(t_min, t_total * 1.0e-12), t_total)

    n_log = max(1, n - 1)
    if n_log == 1 or t_min >= t_total:
        log_times = [t_total]
    else:
        lo = math.log10(t_min)
        hi = math.log10(t_total)
        log_times = [10.0 ** (lo + (hi - lo) * i / (n_log - 1))
                     for i in range(n_log)]
    times = [0.0] + log_times
    return sorted(set(times))


def add_time_point(times, value):
    if value <= 0.0 or value >= times[-1]:
        return times
    if any(abs(t - value) <= 1.0e-12 * max(1.0, times[-1]) for t in times):
        return times
    return sorted(times + [value])


def phase_at_time(t, t_cool, t_meas):
    if t_meas <= 0.0:
        return "cooling"
    return "cooling" if t < t_cool else "measurement"


def build_parser():
    p = argparse.ArgumentParser(
        description="Activity vs time for a decay chain or mass chain after irradiation",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog="""Examples:
  # Sr-90 decay chain: cooling 10 min + measurement 20 min after irradiation
  python3 decay_evolution/chain_activity.py \\
      --yield-file runs/maxwell_1e7/fission_yield.csv \\
      --endf data/endf/decay-version.VIII.1.tar.gz \\
      --irradiation-time "1.5 h" --cooling-time "10 min" \\
      --measurement-time "20 min" --fission-rate 520 \\
      --chain Sr-90 --out-dir runs/maxwell_1e7

  # Whole mass chain A=90
  python3 decay_evolution/chain_activity.py \\
      --yield-file runs/maxwell_1e7/fission_yield.csv \\
      --endf data/endf/decay-version.VIII.1.tar.gz \\
      --irradiation-time "1.5 h" --cooling-time "10 min" \\
      --measurement-time "20 min" --fission-rate 520 \\
      --mass 90 --out-dir runs/maxwell_1e7

  # Arbitrary nuclide list
  python3 decay_evolution/chain_activity.py \\
      --yield-file runs/maxwell_1e7/fission_yield.csv \\
      --endf data/endf/decay-version.VIII.1.tar.gz \\
      --irradiation-time "1.5 h" --cooling-time "10 min" \\
      --measurement-time "20 min" --fission-rate 520 \\
      --nuclides Sr-90 Cs-137 I-131 --out-dir runs/maxwell_1e7
""")
    p.add_argument('--yield-file', default='fission_yield.csv',
                   help="Geant4 fission_yield.csv (default: fission_yield.csv)")
    p.add_argument('--endf', required=True,
                   help="ENDF-6 decay library: .tar.gz, directory, or .endf file")
    p.add_argument('--irradiation-time', default='0',
                   help="irradiation duration (e.g. '1.5 h', '30 d', or seconds)")
    p.add_argument('--cooling-time', required=True,
                   help="cooling duration after irradiation (e.g. '10 min')")
    p.add_argument('--measurement-time', default='0',
                   help="measurement duration after cooling (e.g. '20 min'; default: 0)")
    p.add_argument('--fission-rate', type=float, default=None,
                   help="constant fission rate during irradiation [fissions/s]")
    p.add_argument('--total-fissions', type=float, default=None,
                   help="total fissions; used when irradiation time is zero or "
                        "to derive fission rate")
    selection = p.add_mutually_exclusive_group(required=True)
    selection.add_argument('--chain', default=None,
                           help="parent nuclide, e.g. Sr-90; follows all reachable daughters")
    selection.add_argument('--mass', type=int, default=None,
                           help="mass number A; selects all active nuclides in that mass chain")
    selection.add_argument('--nuclides', nargs='+', default=None,
                           metavar='NUCLIDE',
                           help="arbitrary nuclide list, e.g. --nuclides Sr-90 Cs-137 I-131 "
                                "(comma-separated values also accepted)")
    p.add_argument('--time-points', type=int, default=300,
                   help="number of time-grid points (default: 300)")
    p.add_argument('--time-min', default=None,
                   help="minimum positive time for log grid (e.g. '1 ms' or seconds; "
                        "default: 1 ms or total_time/1000)")
    p.add_argument('--linear-time', action='store_true',
                   help="use a linear time grid instead of log grid")
    p.add_argument('--quantity', choices=('atoms', 'activity'), default='atoms',
                   help="quantity to output and plot: atoms (default) or activity [Bq]")
    p.add_argument('--include-isomers', action='store_true',
                   help="keep ENDF m1/m2 isomer states separately; initial "
                        "fission yields are assigned to ground states")
    p.add_argument('--xlim', nargs=2, metavar=('XMIN', 'XMAX'), default=None,
                   help="x-axis limits after irradiation; time units accepted "
                        "(e.g. --xlim 0 30min)")
    p.add_argument('--ylim', nargs=2, type=float, metavar=('YMIN', 'YMAX'), default=None,
                   help="y-axis limits in atoms or Bq (must be > 0 for log y)")
    p.add_argument('--xticks', nargs='+', metavar='TIME', default=None,
                   help="explicit major x-axis ticks (time units accepted)")
    p.add_argument('--yticks', nargs='+', type=float, metavar='VALUE', default=None,
                   help="explicit major y-axis ticks (atoms or Bq, > 0)")
    p.add_argument('--dpi', type=int, default=150,
                   help="PNG resolution (default: 150)")
    out_group = p.add_mutually_exclusive_group()
    out_group.add_argument('--out', default=None,
                           help="output CSV path; PNG uses same stem")
    out_group.add_argument('--out-dir', default=None,
                           help="output directory (default: current directory)")
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if plt is None:
        parser.error(
            "matplotlib is required for chain activity plots; install with: "
            "python3 -m pip install --user matplotlib")

    try:
        t_irr = parse_time(args.irradiation_time)
        t_cool = parse_time(args.cooling_time)
        t_meas = parse_time(args.measurement_time)
    except ValueError as e:
        parser.error(str(e))
    if t_irr < 0.0 or t_cool < 0.0 or t_meas < 0.0:
        parser.error("times must be non-negative")
    t_total = t_cool + t_meas
    if t_total <= 0.0:
        parser.error("--cooling-time + --measurement-time must be > 0")

    if t_irr > 0.0:
        if args.fission_rate is not None and args.total_fissions is not None:
            parser.error("use either --fission-rate or --total-fissions, not both")
        if args.fission_rate is not None:
            fission_rate = args.fission_rate
            total_fissions = fission_rate * t_irr
        elif args.total_fissions is not None:
            total_fissions = args.total_fissions
            fission_rate = total_fissions / t_irr
        else:
            parser.error("--irradiation-time > 0 requires --fission-rate or --total-fissions")
        if fission_rate <= 0.0 or total_fissions <= 0.0:
            parser.error("fission rate / total fissions must be positive")
    else:
        if args.fission_rate is not None:
            parser.error("--fission-rate requires --irradiation-time > 0")
        fission_rate = None
        total_fissions = args.total_fissions if args.total_fissions is not None else 1.0
        if total_fissions <= 0.0:
            parser.error("--total-fissions must be positive")

    try:
        yields = read_yields(args.yield_file)
    except (OSError, ValueError) as e:
        parser.error(str(e))

    state_resolved = args.include_isomers
    try:
        za_tensor, decay_properties, branching_matrix, info = (
            parse_decay_library_with_info(
                args.endf, extra_za=yields.keys(),
                include_isomers=state_resolved))
    except (OSError, ValueError, RuntimeError) as e:
        parser.error(str(e))

    try:
        solver = ExactBatemanSolver(za_tensor, decay_properties, branching_matrix)
    except RuntimeError as e:
        parser.error(str(e))

    half_life = {
        int(key): float(decay_properties[i, 0])
        for i, key in enumerate(za_tensor.tolist())
    }
    decay_const = {
        int(key): float(decay_properties[i, 1])
        for i, key in enumerate(za_tensor.tolist())
    }

    if t_irr > 0.0:
        production_rates = {
            _key_of(za, 0, state_resolved): y * fission_rate
            for za, y in yields.items()
        }
        after_irradiation = solver.solve_with_production(production_rates, t_irr)
    else:
        produced = {
            _key_of(za, 0, state_resolved): y * total_fissions
            for za, y in yields.items()
        }
        after_irradiation = dict(produced)

    try:
        if args.chain is not None:
            try:
                parent_za, parent_state = name_to_state(args.chain)
            except ValueError as e:
                raise ValueError(str(e))
            if parent_state > 0 and not state_resolved:
                raise ValueError(
                    f"nuclide {args.chain} is an isomer; add --include-isomers")
            parent_key = _key_of(parent_za, parent_state, state_resolved)
            chain_zas = collect_chain(solver, parent_key, state_resolved)
            label_text = args.chain
        elif args.nuclides is not None:
            chain_zas = collect_selected_nuclides(
                solver, args.nuclides, state_resolved)
            label_text = "nuclides_" + "_".join(
                _label(key, state_resolved) for key in chain_zas)
        else:
            if args.mass <= 0 or args.mass > 999:
                raise ValueError("mass number must be in 1..999")
            chain_zas = collect_mass_chain(
                solver, yields, args.mass, state_resolved)
            if not chain_zas:
                raise ValueError(
                    f"no active nuclides found for mass number A={args.mass}")
            label_text = f"mass_{args.mass}"
    except ValueError as e:
        parser.error(str(e))

    try:
        t_min = parse_time(args.time_min) if args.time_min is not None else None
        xlim = ([parse_time(v) for v in args.xlim]
                if args.xlim is not None else None)
        xticks = ([parse_time(v) for v in args.xticks]
                  if args.xticks is not None else None)
    except ValueError as e:
        parser.error(str(e))
    if xlim is not None:
        if xlim[0] < 0.0 or xlim[1] <= xlim[0]:
            parser.error("--xlim must satisfy 0 <= XMIN < XMAX")
        if not args.linear_time and xlim[0] <= 0.0:
            parser.error("--xlim XMIN must be > 0 for log x-axis")
    if xticks is not None:
        if not args.linear_time and any(v <= 0.0 for v in xticks):
            parser.error("--xticks values must be > 0 for log x-axis")
        if any(v < 0.0 for v in xticks):
            parser.error("--xticks values must be non-negative")
    if args.ylim is not None:
        if args.ylim[0] <= 0.0 or args.ylim[1] <= args.ylim[0]:
            parser.error("--ylim must satisfy 0 < YMIN < YMAX for log y-axis")
    if args.yticks is not None:
        if any(v <= 0.0 for v in args.yticks):
            parser.error("--yticks values must be > 0 for log y-axis")

    times = build_time_grid(t_total, args.time_points, t_min, args.linear_time)
    if t_cool > 0.0 and t_cool < t_total:
        times = add_time_point(times, t_cool)

    series = solver.solve_time_series(
        after_irradiation, times, selected_za=chain_zas)

    # Convert atoms to the requested output quantity at each time.
    quantities = {}
    for za in chain_zas:
        atoms_list = series.get(za, [0.0] * len(times))
        if args.quantity == 'activity':
            lam = decay_const.get(za, 0.0)
            quantities[za] = [lam * atoms for atoms in atoms_list]
        else:
            quantities[za] = list(atoms_list)

    out_dir = args.out_dir if args.out_dir is not None else None
    if args.out is not None:
        csv_path = args.out
        target_dir = os.path.dirname(os.path.abspath(csv_path)) or os.getcwd()
    else:
        target_dir = os.path.abspath(out_dir) if out_dir is not None else os.getcwd()
        csv_path = os.path.join(
            target_dir, f"chain_activity_{safe_filename_label(label_text)}.csv")
    os.makedirs(target_dir, exist_ok=True)
    png_path = os.path.splitext(csv_path)[0] + ".png"

    labels = {za: _label(za, state_resolved) for za in chain_zas}
    column_suffix = '_activity_Bq' if args.quantity == 'activity' else '_atoms'
    value_columns = [f"{labels[za]}{column_suffix}" for za in chain_zas]
    fieldnames = ['time_s', 'time', 'phase'] + value_columns

    with open(csv_path, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(fieldnames)
        for i, t in enumerate(times):
            row = [f"{t:.12g}", format_human_time(t),
                   phase_at_time(t, t_cool, t_meas)]
            for za in chain_zas:
                value = quantities[za][i]
                row.append(f"{value:.12e}")
            writer.writerow(row)

    # Plot positive time points on log x; include t=0 only for linear x.
    if args.linear_time:
        plot_indices = list(range(len(times)))
    else:
        plot_indices = [i for i, t in enumerate(times) if t > 0.0]
    if not plot_indices:
        plot_indices = [0]

    fig, ax = plt.subplots(figsize=(10, 6))
    colors = plt.get_cmap('tab20')
    plotted = 0
    for idx, za in enumerate(chain_zas):
        if args.quantity == 'activity' and decay_const.get(za, 0.0) <= 0.0:
            continue
        xs = [times[i] for i in plot_indices]
        ys = [quantities[za][i] for i in plot_indices]
        if max(ys) <= 0.0:
            continue
        ax.plot(xs, ys, color=colors(idx % 20),
                label=f"{labels[za]} (T1/2={format_half_life(half_life[za])})",
                linewidth=1.5)
        plotted += 1

    if plotted == 0:
        ax.text(0.5, 0.5, 'No nuclides with positive values in selected list',
                transform=ax.transAxes, ha='center', va='center')

    if not args.linear_time:
        ax.set_xscale('log')
    ax.set_yscale('log')
    ax.set_xlabel('Time after end of irradiation [s]')
    if args.quantity == 'activity':
        ax.set_ylabel('Activity [Bq]')
        title = f"Activity vs time: {label_text}"
    else:
        ax.set_ylabel('Atom number')
        title = f"Atom number vs time: {label_text}"
    ax.set_title(title)
    ax.grid(True, which='both', alpha=0.3)
    if t_meas > 0.0:
        if t_cool > 0.0:
            ax.axvline(t_cool, color='gray', linestyle=':', linewidth=1.2,
                       label='measurement start')
        ax.axvline(t_total, color='gray', linestyle='--', linewidth=1.2,
                   label='measurement end')
        if t_total > 0.0:
            ax.set_xlim(right=t_total * 1.25)
    if xlim is not None:
        ax.set_xlim(*xlim)
    if args.ylim is not None:
        ax.set_ylim(*args.ylim)
    if xticks is not None:
        ax.set_xticks(xticks)
    if args.yticks is not None:
        ax.set_yticks(args.yticks)
    if plotted > 0:
        ax.legend(fontsize=8, loc='best')
    fig.tight_layout()
    fig.savefig(png_path, dpi=args.dpi)
    plt.close(fig)

    print(f"ENDF nuclides loaded : {info['nuclide_count']}")
    print(f"Yield nuclides       : {len(yields)}")
    print(f"Selected nuclides    : {len(chain_zas)} "
          f"({', '.join(labels[za] for za in chain_zas)})")
    print(f"Irradiation time     : {t_irr:.6g} s")
    print(f"Cooling time         : {t_cool:.6g} s")
    print(f"Measurement time     : {t_meas:.6g} s")
    print(f"Total plotted time   : {t_total:.6g} s "
          f"({format_human_time(t_total)})")
    print(f"Time points          : {len(times)}")
    print(f"Wrote {os.path.abspath(csv_path)}")
    print(f"Wrote {os.path.abspath(png_path)}")


if __name__ == '__main__':
    main()
