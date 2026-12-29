#!/usr/bin/env python3
"""Evolution of fission-product inventories with ENDF decay data.

Pipeline:
  1. read independent fission yields from a Geant4 ``fission_yield.csv``;
  2. parse an ENDF-6 decay library (ENDF/B-VIII.1 archive, directory, or file);
  3. evolve the inventory during irradiation (constant fission rate) and then
     during cooling with the Bateman equations;
  4. write the nuclide atom numbers to a CSV file.

The ENDF parser and solver live in the vendored ``slayer`` package. The
solver uses an analytic Bateman recursion along the decay DAG because the
decay constants of fission products span many orders of magnitude.

Notes:
  * Requires PyTorch (a Slayer dependency), e.g.
    ``python3 -m pip install --user torch --index-url https://download.pytorch.org/whl/cpu``.
  * By default ENDF metastable states are collapsed onto their ground state.
    Use --include-isomers to keep ENDF m1/m2 states separately; Geant4
    independent yields (Z, A) are then assigned to the ground state and
    isomers are populated through ENDF decay feeding.
  * Emitted neutrons/protons/alphas are not counted as separate nuclides;
    only the residual nucleus of each decay channel is tracked.
  * Fission-yield nuclides absent from the ENDF library are kept as stable
    and reported on stderr.

Example:
  python3 decay_evolution/decay_evolution.py \\
      --yield-file runs/maxwell_1e8/fission_yield.csv \\
      --endf data/endf/decay-version.VIII.1.tar.gz \\
      --irradiation-time "1 y" \\
      --cooling-time "7 d" \\
      --fission-rate 1e10 \\
      --out runs/maxwell_1e8/nuclide_inventory.csv
"""

import argparse
import csv
import math
import os
import re
import sys
import warnings

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

warnings.filterwarnings("ignore", message="Failed to initialize NumPy.*")

from slayer.parser import parse_decay_library_with_info
from slayer.solver import ExactBatemanSolver
from slayer.nuclide import (za_to_name, state_id_to_name, encode_state_id,
                            decode_state_id)


SECONDS_PER_YEAR = 365.25 * 86400.0
TIME_UNITS = {
    'ns': 1.0e-9, 'us': 1.0e-6, 'ms': 1.0e-3,
    's': 1.0, 'sec': 1.0, 'second': 1.0, 'seconds': 1.0,
    'min': 60.0, 'minute': 60.0, 'minutes': 60.0,
    'h': 3600.0, 'hr': 3600.0, 'hour': 3600.0, 'hours': 3600.0,
    'd': 86400.0, 'day': 86400.0, 'days': 86400.0,
    'y': SECONDS_PER_YEAR, 'yr': SECONDS_PER_YEAR,
    'year': SECONDS_PER_YEAR, 'years': SECONDS_PER_YEAR,
    'ky': 1.0e3 * SECONDS_PER_YEAR, 'my': 1.0e6 * SECONDS_PER_YEAR,
    'gy': 1.0e9 * SECONDS_PER_YEAR,
}


_TIME_RE = re.compile(
    r'^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z]*)\s*$')


def parse_time(text):
    match = _TIME_RE.match(str(text))
    if match is None:
        raise ValueError(f"cannot parse time: {text!r}")
    value = float(match.group(1))
    if value < 0.0:
        raise ValueError(f"time must be non-negative: {text!r}")
    unit = match.group(2)
    if not unit:
        return value
    key = unit.lower()
    if key not in TIME_UNITS:
        raise ValueError(
            f"unknown time unit {unit!r} in {text!r}; supported: "
            "ns, us, ms, s, min, h, d, y, ky, My, Gy")
    return value * TIME_UNITS[key]


def read_yields(path):
    yields = {}
    with open(path, 'r', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: empty CSV file")
        if 'independent_yield' not in reader.fieldnames:
            raise ValueError(
                f"{path}: missing 'independent_yield' column "
                "(expected Geant4 fission_yield.csv)")
        for row in reader:
            try:
                Z = int(float(row['Z']))
                A = int(float(row['A']))
                y = float(row['independent_yield'])
            except (KeyError, TypeError, ValueError):
                continue
            if y > 0.0:
                yields[Z * 1000 + A] = y
    if not yields:
        raise ValueError(f"{path}: no positive independent yields found")
    return yields


def nuclide_label(key, state_resolved=False):
    try:
        if state_resolved:
            return state_id_to_name(key)
        return za_to_name(key)
    except ValueError:
        if state_resolved:
            za, state = decode_state_id(key)
            return f"Z{za // 1000}-A{za % 1000}m{state}"
        return f"Z{key // 1000}-A{key % 1000}"


def build_parser():
    p = argparse.ArgumentParser(
        description="Bateman evolution of Geant4 fission yields with ENDF decay data",
        formatter_class=argparse.RawTextHelpFormatter,
        epilog="""Examples:
  # 1e10 fissions/s for 1 year, then cool for 7 days
  python3 decay_evolution/decay_evolution.py \\
      --yield-file runs/maxwell_1e8/fission_yield.csv \\
      --endf data/endf/decay-version.VIII.1.tar.gz \\
      --irradiation-time "1 y" --cooling-time "7 d" \\
      --fission-rate 1e10 \\
      --out runs/maxwell_1e8/nuclide_inventory.csv

  # instantaneous irradiation of 1e18 fissions, cool for 1 day;
  # choose only the output directory (file name defaults to nuclide_inventory.csv)
  python3 decay_evolution/decay_evolution.py \\
      --yield-file runs/maxwell_1e8/fission_yield.csv \\
      --endf data/endf/decay-version.VIII.1.tar.gz \\
      --cooling-time "1 d" --total-fissions 1e18 \\
      --out-dir runs/maxwell_1e8
""")
    p.add_argument('--yield-file', default='fission_yield.csv',
                   help="Geant4 fission_yield.csv (default: fission_yield.csv)")
    p.add_argument('--endf', required=True,
                   help="ENDF-6 decay library: .tar.gz, extracted directory, or .endf file")
    p.add_argument('--irradiation-time', default='0',
                   help="irradiation duration (e.g. '1 y', '30 d', or seconds; default: 0)")
    p.add_argument('--cooling-time', required=True,
                   help="cooling duration after irradiation (e.g. '7 d')")
    p.add_argument('--fission-rate', type=float, default=None,
                   help="constant fission rate during irradiation [fissions/s]")
    p.add_argument('--total-fissions', type=float, default=None,
                   help="total fissions; if irradiation time is zero this is the "
                        "instantaneous inventory scale [fissions]")
    p.add_argument('--min-atoms', type=float, default=0.0,
                   help="only write nuclides with final atoms above this value")
    p.add_argument('--top', type=int, default=15,
                   help="number of most abundant nuclides to print (default: 15)")
    p.add_argument('--include-isomers', action='store_true',
                   help="keep ENDF m1/m2 isomer states separately; initial "
                        "fission yields are assigned to ground states")
    out_group = p.add_mutually_exclusive_group()
    out_group.add_argument('--out', default=None,
                           help="output CSV file path "
                                "(default: ./nuclide_inventory.csv)")
    out_group.add_argument('--out-dir', default=None,
                           help="output directory; file name is fixed to "
                                "nuclide_inventory.csv (default: current directory)")
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.out is None:
        target_dir = args.out_dir if args.out_dir is not None else os.getcwd()
        args.out = os.path.join(target_dir, 'nuclide_inventory.csv')

    try:
        t_irr = parse_time(args.irradiation_time)
        t_cool = parse_time(args.cooling_time)
    except ValueError as e:
        parser.error(str(e))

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
        total_fissions = (args.total_fissions
                          if args.total_fissions is not None else 1.0)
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

    def ground_key(za):
        return encode_state_id(za, 0) if state_resolved else za

    produced = {ground_key(za): y * total_fissions for za, y in yields.items()}

    if t_irr > 0.0:
        production_rates = {
            ground_key(za): y * fission_rate for za, y in yields.items()
        }
        after_irradiation = solver.solve_with_production(production_rates, t_irr)
    else:
        after_irradiation = dict(produced)

    if t_cool > 0.0:
        final_inventory = solver.solve(after_irradiation, t_cool)
    else:
        final_inventory = dict(after_irradiation)

    all_keys = (set(produced) | set(after_irradiation) | set(final_inventory))
    rows = []
    for key in all_keys:
        n_final = final_inventory.get(key, 0.0)
        if n_final <= args.min_atoms or n_final <= 0.0:
            continue
        if state_resolved:
            za, state = decode_state_id(key)
        else:
            za, state = key, 0
        row = {
            'Z': za // 1000,
            'A': za % 1000,
            'nuclide': nuclide_label(key, state_resolved),
            'half_life_s': half_life.get(key, 0.0),
            'decay_constant_s-1': decay_const.get(key, 0.0),
            'initial_yield_per_fission': yields.get(za, 0.0) if state == 0 else 0.0,
            'primary_atoms_produced': produced.get(key, 0.0),
            'atoms_after_irradiation': after_irradiation.get(key, 0.0),
            'atoms_after_cooling': n_final,
            'activity_Bq': decay_const.get(key, 0.0) * n_final,
        }
        if state_resolved:
            row['state'] = state
        rows.append(row)
    rows.sort(key=lambda r: (r['Z'], r['A'], r.get('state', 0)))

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)
    fieldnames = [
        'Z', 'A', 'nuclide',
    ] + (['state'] if state_resolved else []) + [
        'half_life_s', 'decay_constant_s-1',
        'initial_yield_per_fission', 'primary_atoms_produced',
        'atoms_after_irradiation', 'atoms_after_cooling', 'activity_Bq',
    ]
    with open(args.out, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"ENDF nuclides loaded : {info['nuclide_count']}")
    print(f"Yield nuclides       : {len(yields)} "
          f"(sum independent yield = {math.fsum(yields.values()):.6f})")
    if info['missing_extra']:
        names = ", ".join(nuclide_label(key, state_resolved)
                          for key in info['missing_extra'])
        print(f"Warning: no ENDF decay data for {names}; treated as stable",
              file=sys.stderr)
    print(f"Total fissions       : {total_fissions:.6g}")
    if fission_rate is not None:
        print(f"Fission rate         : {fission_rate:.6g} /s")
    print(f"Irradiation time     : {t_irr:.6g} s")
    print(f"Cooling time         : {t_cool:.6g} s")
    print(f"Final inventory      : {len(rows)} nuclides, "
          f"{math.fsum(r['atoms_after_cooling'] for r in rows):.6g} atoms")

    top_rows = sorted(rows, key=lambda r: r['atoms_after_cooling'], reverse=True)
    if args.top > 0 and top_rows:
        print(f"\nTop {min(args.top, len(top_rows))} nuclides after cooling:")
        print(f"{'nuclide':>10} {'atoms':>14} {'activity[Bq]':>14}")
        for r in top_rows[:args.top]:
            print(f"{r['nuclide']:>10} {r['atoms_after_cooling']:>14.5e} "
                  f"{r['activity_Bq']:>14.5e}")
    print(f"\nWrote {os.path.abspath(args.out)}")


if __name__ == '__main__':
    main()
