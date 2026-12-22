"""Starfield Furrifier — make the NPC population furry.

Usage:
    python sf_furrify.py [--out FOLDER | FOLDER\\Plugin.esm] [--hair] [--facegen] [--keep-hair] ...

--out is the output folder, or a plugin file in it (a folder gets FSFNPC.esm; no --out is the game's
Data folder). Everything the run writes goes there: the plugin, the fitted hair and its plugin
(--hair), the FaceGen (--facegen), the crowd skeleton (--crowd-skeleton). The scheme and the race
definitions come from Data\\FSFTools\\furrify, where a mod ships them, unless --scheme/--races say.

Reads the active load order (or a specific plugin tree), classifies every HumanRace NPC, assigns
furry races by weighted probability, and writes one ESM with the NPC overrides, the crowd outfits
and heads, and the outfits holding a piece the race has its own copy of (race_pieces: bare-skin
arms, helmets). Crowd actors themselves aren't changed: see crowd_builder.
"""
import argparse
import fnmatch
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import fsftools
from fsftools import game_files
from fsftools.classify import Classifier
from fsftools.probability import RaceAssigner
from fsftools.config import load_scheme, load_builtin, load_races
from fsftools import report
from fsftools.errors import FurrifyError
from fsftools.load_order import active_order, load_plugins, order_for_plugin
from fsftools.plugin_loader import discover_data_dir
from fsftools.crowd_builder import (RETIRED_PLUGIN, add_crowd, check_beard_colors,
                                    check_beard_models, copy_skeleton, crowd_plan, crowd_skeleton_paths,
                                    write_test_batch)
from fsftools.furrify_npc import DesignError, plan_npc
from fsftools.race_pieces import add_race_pieces
from esplib import Plugin
from fsftools.race_data import RaceAppearance, avm_index, race_avm, tint_plugin_path, without_tint_plugins


PLUGIN_EXTENSIONS = ('.esm', '.esp', '.esl')
DEFAULT_PLUGIN = 'FSFNPC.esm'


def resolve_out(out, data_dir: Path):
    """(output folder, plugin name) from --out: a path ending in a plugin extension is the plugin
    (a bare name goes in Data), anything else a folder that gets the default plugin; none is Data."""
    if out is None:
        return Path(data_dir), DEFAULT_PLUGIN
    out = Path(out)
    if out.suffix.lower() in PLUGIN_EXTENSIONS:
        return (Path(data_dir) if out.parent == Path('.') else out.parent), out.name
    return out, DEFAULT_PLUGIN


# builtin.toml ships inside the package, so it's found the same way from the scripts and the exe.
BUILTIN = Path(fsftools.__file__).resolve().parent / 'builtin.toml'
# Where a mod ships its furrifier data, under the game's Data folder.
TOOLS_DATA = Path('FSFTools') / 'furrify'


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Starfield Furrifier",
        epilog="The scheme's [run] table gives the usual flags (keep_hair = true, out = \"...\"); a flag "
               "here wins, and --no-<flag> turns one off.")
    p.add_argument('--scheme', type=Path, default=None,
                   help=f'Scheme TOML (probabilities, pins, excludes). Default: Data\\{TOOLS_DATA}\\scheme.toml')
    p.add_argument('--builtin', type=Path, default=BUILTIN,
                   help='Classification rules TOML (default: the one shipped with the tools)')
    p.add_argument('--races', type=Path, default=None,
                   help=f'Directory of per-race TOML definitions. Default: Data\\{TOOLS_DATA}\\races')
    p.add_argument('--plugin', type=str, default=None,
                   help='Load order from this plugin + masters (default: full active order)')
    p.add_argument('--plugins-txt', type=Path, default=None,
                   help="The active load order from this Plugins.txt (default: the game's)")
    p.add_argument('--data', type=Path, default=None,
                   help='Game Data directory (default: auto-discover)')
    p.add_argument('--overlay', type=Path, metavar='DIR',
                   help='A folder laid out like Data whose files win over Data\'s, like a mod installed '
                        'but not deployed (an overlay.toml there can hide the mods it replaces)')
    p.add_argument('--out', type=Path, default=None,
                   help=f'Output folder, or a plugin in it (a folder gets {DEFAULT_PLUGIN}; a name alone '
                        f'goes in Data). Default: Data\\{DEFAULT_PLUGIN}')
    p.add_argument('--only', action='append', default=[], metavar='GLOB',
                   help='Only furrify NPCs whose EditorID matches (repeatable), and leave crowds '
                        'alone unless --crowd-test; for test plugins')
    p.add_argument('--crowd-test', action=argparse.BooleanOptionalAction, default=None,
                   help='Also write test NPCs, one per sex and body type, and a console batch that '
                        'places them: bat fsfnpc_crowd')
    p.add_argument('--crowd-skeleton', action=argparse.BooleanOptionalAction, default=None,
                   help='Copy the crowd skeleton with tail bones over vanilla\'s, in the output folder')
    p.add_argument('--facegen', action=argparse.BooleanOptionalAction, default=None,
                   help='Also bake each NPC\'s FaceGen, in the output folder')
    p.add_argument('--hair', action=argparse.BooleanOptionalAction, default=None,
                   help='Fit the human hair to each race\'s head first, into the output folder and its '
                        'hair plugin (only the hairs whose sources changed are fitted again); '
                        'implies --keep-hair')
    p.add_argument('--hair-only', action='store_true', help='Fit the hair and stop')
    p.add_argument('--ears-fixed', action=argparse.BooleanOptionalAction, default=None,
                   help='The fitted hair doesn\'t follow the ears (default: it does)')
    p.add_argument('--keep-hair', action=argparse.BooleanOptionalAction, default=None,
                   help='Furrified NPCs keep their own hair, fitted to the race\'s head where the load '
                        'order has a fitted copy (--hair makes them), and crowds their outfit\'s hair '
                        'list. Without it or --hair, they get no hair')
    p.add_argument('--assets', type=Path, metavar='DIR',
                   help='Unpacked vanilla assets, laid out like Data: a fallback for a file that is neither '
                        'loose in Data nor in its archives')
    p.add_argument('--fit-heads', type=Path, metavar='DIR',
                   help="Stand-in heads for the hair fit, with a fit_heads.toml. Default: fit_heads "
                        "beside the races folder, if it's there")
    p.add_argument('--dry-run', action='store_true',
                   help='Classify and assign but do not write the plugin')
    p.add_argument('--show', action='append', default=[], metavar='EDITORID',
                   help='Print this NPC\'s look as a [npcs.<EditorID>] design to paste into the scheme '
                        'and edit (repeatable). Implies --only and --dry-run; give your usual flags '
                        '(--keep-hair) so it shows what your run makes')
    p.add_argument('--verbose', '-v', action='store_true')
    p.add_argument('--log', type=Path, metavar='FILE',
                   help='Also write everything printed, errors included, to this file')
    args = p.parse_args(argv)
    # Fitting the hair is for wearing it: --hair alone used to fit it and put it on no one.
    if args.hair:
        args.keep_hair = True
    if args.show:
        args.only += args.show
        args.dry_run = True
    return args


def banner(args) -> str:
    """A big, unmissable start-of-run marker: scrolling back through a console full of earlier
    runs, this is where this one begins."""
    import datetime
    if args.hair_only:
        what = 'hair fit only'
    elif args.show:
        what = f"show {', '.join(args.show)} (dry run)"
    else:
        what = 'dry run' if args.dry_run else 'full run'
        if args.only:
            what += f", only {', '.join(args.only)}"
    bar = '#' * 72
    return (f"\n\n{bar}\n{bar}\n##\n##   SF FURRIFIER {fsftools.__version__}   {datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n"
            f"##   {what}\n##\n{bar}\n{bar}\n\n")


def main():
    args = parse_args()
    if args.log:
        from fsftools import tee
        tee.start(args.log)
        args.logging = True
    args.banner = banner(args)
    print(args.banner, end='')
    try:
        with report.counting() as counted:
            code = run(args)
        print(report.summary(code, counted.warnings, getattr(args, 'refused', 0)))
        return code
    except (ValueError, OSError) as e:
        # A mistake in the files or a file that isn't there (FurrifyError and its kin): one line.
        # Anything else is a bug, and keeps its traceback.
        print(f"ERROR: {e}")
        if args.verbose:
            import traceback
            traceback.print_exc(file=sys.stdout)
        return 2


@dataclass
class Run:
    """One furrifier run: what each stage found, for the stages after it."""
    args: argparse.Namespace
    data_dir: Path = None
    out_dir: Path = None
    out_name: str = None
    scheme: object = None
    builtin: object = None
    races: dict = None
    crowds: object = None              # crowd_builder.CrowdPlan; None for an --only run
    order: list = None
    plugins: object = None
    appearances: dict = field(default_factory=dict)
    crowd_hair: object = None
    kin: object = None
    assigner: object = None
    changes: list = field(default_factory=list)          # NpcChange, one per furrified NPC
    templated: list = field(default_factory=list)        # EditorIDs of the NPCs left to their templates
    final: dict = field(default_factory=dict)            # EditorID -> the race it ends up with
    class_counts: dict = field(default_factory=dict)
    race_counts: dict = field(default_factory=dict)
    no_appearance: int = 0
    human: int = 0
    no_config: int = 0
    plan_seconds: float = 0.0


def run(args):
    """The furrifier, from parsed arguments. Returns the exit code; a mistake the user can fix
    raises FurrifyError (main prints it)."""
    r = load_config(args)
    load_world(r)
    if fit_hair(r):
        return 0
    plan_all(r)
    report_plan(r)
    if args.dry_run:
        return 0
    errors = write(r)
    bake(r)
    args.refused = errors              # a count; write_output listed them (NOT WRITTEN)
    return 1 if errors else 0


def load_config(args) -> Run:
    """The scheme, race and rule files, every mistake in them at once, and the crowd plan.
    Nothing from the load order yet."""
    r = Run(args)
    # Discover data directory: the scheme and race definitions default to the copies a mod
    # deploys there.
    data_dir = args.data or discover_data_dir()
    print(f"Data: {data_dir}")
    if args.overlay:
        from fsftools.overlay import overlay_roots
        data_dir = Path(overlay_roots([data_dir], args.overlay)[0][0])
    r.data_dir = data_dir
    if args.scheme is None:
        args.scheme = Path(data_dir) / TOOLS_DATA / 'scheme.toml'
    if args.races is None:
        args.races = Path(data_dir) / TOOLS_DATA / 'races'
    for what, path, test in (('scheme', args.scheme, Path.is_file), ('races folder', args.races, Path.is_dir)):
        if not test(path):
            raise FurrifyError(f"no {what} at {path}")

    # Load configuration. The scheme's [run] gives the flags the command line left out.
    r.scheme = scheme = load_scheme(args.scheme)
    with_run_defaults(args, scheme.run, args.scheme.parent)
    if args.log and not getattr(args, 'logging', False):
        from fsftools import tee
        tee.start(args.log)                # from [run]: the lines above are only on the terminal
        tee.write_log_only(getattr(args, 'banner', ''))
    r.out_dir, r.out_name = resolve_out(args.out, data_dir)
    print(f"Scheme: {args.scheme}")
    print(f"Output: {r.out_dir / r.out_name}")
    r.builtin = builtin = load_builtin(args.builtin)
    r.races = races = load_races(args.races)
    # Every mistake in the files, listed at once, before anything is loaded.
    from fsftools.classify import DEFAULT_CLASS
    from fsftools.config import check_names
    problems = [f"{c.path.name}: {p}" for c in races.values() for p in c.problems]
    problems += [f"{args.scheme.name}: {p}" for p in
                 check_names(scheme, races, {rule.class_name for rule in builtin.rules} | {DEFAULT_CLASS})]
    if problems:
        raise FurrifyError("the configuration has mistakes:\n  " + '\n  '.join(problems))

    print(f"Scheme: {len(scheme.class_probabilities)} classes, "
          f"{len(scheme.npc_assignments)} pinned NPCs")
    print(f"Rules: {len(builtin.rules)} classification rules")
    print(f"Races: {', '.join(c.editorid for c in races.values())}")

    # What crowds will get; a bad configuration stops here.
    if not args.only or args.crowd_test:
        r.crowds = crowd_plan(races, scheme)
        for line in r.crowds.warnings:
            print(f"  WARNING: {line}")
    return r


def load_world(r: Run):
    """The load order and its plugins, and what each race offers in it. A configuration naming
    something its plugins lack stops here."""
    args, data_dir, races = r.args, r.data_dir, r.races
    t0 = time.time()
    if args.plugin:
        order = order_for_plugin(data_dir, args.plugin)
    else:
        order = active_order(data_dir, args.plugins_txt)
    # Our own previous output must not count as an override: its NPCs are no longer human.
    order = [n for n in order if n.lower() != r.out_name.lower()]
    if r.crowds and r.crowds.races and RETIRED_PLUGIN.lower() in (n.lower() for n in order):
        print(f"  WARNING: {RETIRED_PLUGIN} is in the load order. This plugin replaces it: disable it.")
    # Assets come from the archives of the plugins the game loads, the active player plugin's too.
    game_files.use(data_dir, order, assets=args.assets)
    # The player plugins are alternatives; whichever is active must not change the result.
    r.order = order = without_tint_plugins(order, [c.tint_plugin for c in races.values()])
    r.plugins = plugins = load_plugins(data_dir, order, progress=True,
                                       missing=lambda n: print(f'  WARNING: {n} could not be loaded'))
    print(f"Loaded {len(order)} plugins in {time.time()-t0:.1f}s")

    base_avm = avm_index(plugins, order)
    if r.crowds:
        check_beard_colors(r.crowds, base_avm)
        check_beard_models(r.crowds, data_dir)
    for edid, c in races.items():
        tint = None
        if c.tint_plugin:
            path = tint_plugin_path(c.tint_plugin, data_dir)
            tint = Plugin.load(str(path), only_signatures={'AVMD'})
            from fsftools import formids
            formids.settle(tint, plugins)        # read from its own folder, without its masters
            print(f"  {edid}: tints from {path}")
        r.appearances[edid] = RaceAppearance(c, plugins, race_avm(base_avm, tint), data_dir)
    for appearance in r.appearances.values():
        for line in appearance.warnings:
            print(f"  WARNING: {line}")


def fit_hair(r: Run) -> bool:
    """Hair first (--hair): --keep-hair takes the fitted copies, so they must be in the load order.
    True when the run ends here (--hair-only)."""
    args = r.args
    if not (args.hair or args.hair_only):
        return False
    from fsftools import hair_stage
    from fsftools.plugin_loader import use_plugin_file
    t_hair = time.time()
    print("\nFitting hair:")
    hair_plugin = hair_stage.run(r.plugins, r.data_dir, list(r.races.values()), r.out_dir, assets=args.assets,
                                 ears_move_hair=not args.ears_fixed, dry_run=args.dry_run,
                                 verbose=args.verbose,
                                 fit_heads=args.fit_heads or Path(args.races).parent / 'fit_heads')
    if r.crowds and r.crowds.races:
        from fsftools import crowd_hair as crowd_hair_stage
        r.crowd_hair = crowd_hair_stage.fit(r.plugins, r.order, r.data_dir, r.crowds, r.races, r.out_dir,
                                            assets=args.assets, dry_run=args.dry_run,
                                            verbose=args.verbose)
    print(f"  ({time.time() - t_hair:.0f}s)")
    if args.hair_only:
        return True
    if hair_plugin is not None:
        use_plugin_file(r.plugins, r.order, hair_plugin)
    return False


def plan_all(r: Run):
    """Classify every human NPC and plan each one's furrification (furrify_npc.plan_npc)."""
    from fsftools.kinship import Kinship, collect_people
    args, scheme, races = r.args, r.scheme, r.races
    t1 = time.time()
    # Everyone first: families, quest copies and parents reach past --only.
    people, entries = collect_people(r.plugins, r.order, Classifier(r.builtin.rules), r.data_dir)
    r.kin = kin = Kinship(people, r.builtin.kin, scheme)
    r.assigner = assigner = RaceAssigner(scheme, races, kin)
    no_child_race, stay_human = set(), []
    design_problems: list[str] = []
    designs = designs_by_npc(scheme, kin, design_problems)

    def count(race):
        r.race_counts[race] = r.race_counts.get(race, 0) + 1

    for npc, edid, cls, child in entries:
        if args.only and not matches(edid, args.only):
            continue
        r.class_counts[cls] = r.class_counts.get(cls, 0) + 1
        if cls == 'CLASS_SKIP':
            r.no_appearance += 1
            continue
        try:
            planned = plan_npc(npc, edid, cls, child, assigner, races, r.appearances, r.plugins,
                               design=designs.get(edid), keep_hair=args.keep_hair,
                               beard_rule=kin.beard_rule(edid))
        except DesignError as e:
            design_problems.append(str(e))
            continue
        r.final[edid] = planned.race
        if planned.skipped in ('human', 'no_child_race'):
            if planned.skipped == 'no_child_race' and planned.adult_race not in no_child_race:
                print(f"  WARNING: {planned.adult_race} has no child race in the load order "
                      f"({planned.child_race or 'none in its TOML'}; sf_races build makes it): its children stay human")
                no_child_race.add(planned.adult_race)
            count('HUMAN')
            r.human += 1
            stay_human.append(npc)
            continue
        count(planned.race)
        if planned.skipped == 'no_config':
            print(f"  WARNING: no race config for {planned.adult_race}, skipping {edid}")
            r.no_config += 1
            continue
        r.changes.append(planned.change)

    report_unmatched_designs(r, sorted(set(scheme.npcs) - set(people)))
    if design_problems:
        raise FurrifyError("the scheme's [npcs] designs have mistakes:\n  "
                           + '\n  '.join(line.replace('\n', '\n  ') for line in design_problems))
    leave_to_templates(r, set(designs) | set(scheme.npc_assignments), stay_human)
    r.plan_seconds = time.time() - t1


def leave_to_templates(r: Run, own_look: set, stay_human: list):
    """Take the NPCs whose look comes from a furrified template out of the changes: the game ignores
    their own (npc_templates). The same goes for those the odds left human (stay_human, NPC records):
    what they rolled isn't what they'll be, so they aren't counted as human."""
    from fsftools.npc_templates import template_users
    groups = {**{child: f'child:{child}' for child in r.kin.parent}, **r.kin.group_of}
    humans = {npc.editor_id for npc in stay_human}
    users = template_users([c.source for c in r.changes] + stay_human, r.plugins, own_look, humans,
                           bool(r.crowds), groups)
    r.templated = sorted(users)
    for c in r.changes:
        if c.npc_editorid in users:
            r.race_counts[c.new_race_edid] -= 1
    r.changes = [c for c in r.changes if c.npc_editorid not in users]
    if users & humans:
        r.race_counts['HUMAN'] -= len(users & humans)
        r.human -= len(users & humans)


def report_plan(r: Run):
    """What the plan does: counts, families (--verbose), designs, and --show."""
    args, races, scheme = r.args, r.races, r.scheme
    total = sum(r.class_counts.values())
    print(f"\nClassified {total} NPCs in {r.plan_seconds:.1f}s:")
    for cls, n in sorted(r.class_counts.items(), key=lambda x: -x[1]):
        print(f"  {cls}: {n}")

    print("\nAssignment:")
    for race, n in sorted(r.race_counts.items(), key=lambda x: -x[1]):
        print(f"  {race}: {n}")

    report.detail(kinship_text(r.kin, r.assigner, r.final), args.verbose)
    designed = [c for c in r.changes if c.designed]
    if designed:
        print("\nDesigned NPCs:")
        for c in designed:
            print(f"  {c.npc_editorid} designed: {', '.join(c.designed)}")

    print(f"\n{len(r.changes)} individual NPCs to furrify")
    if r.templated:
        print(f"{len(r.templated)} more take their look from a template, and are left to it")
    if r.crowds:
        print(f"Crowd shares: {r.crowds.shares or 'none'}; heads per race and breed: "
              f"{ {race: {b: len(p) for b, p in plan.heads.items()} for race, plan in r.crowds.races.items()} }")
    print(f"{r.no_appearance} have no appearance data and are not furrified")
    if r.human:
        print(f"{r.human} stay human (the odds gave them no furry race)")
    if r.no_config:
        print(f"{r.no_config} skipped: their race has no config")

    report.detail('\nSample individual changes:\n' + '\n'.join(
        f"  {c.npc_editorid} -> {c.new_race_edid}/{c.breed_name} tone={c.new_ston} "
        f"{c.phenotype} parts={[h.editor_id for h in c.head_parts]} "
        f"tints={[t.option for t in c.tints]}" for c in r.changes[:10]), args.verbose)

    if args.show:
        from fsftools.npc_design import show
        from fsftools.npc_templates import uses_template
        shown = [c for c in r.changes if matches(c.npc_editorid, args.show)]
        kids = {c.child_race_editorid for c in races.values() if c.child_race_editorid}
        print("\n# --show: paste into the scheme, delete what you're happy with, edit the rest")
        for c in shown:
            own = scheme.npcs.get(c.npc_editorid)
            if own is None and uses_template(c.source):
                print(f"# {c.npc_editorid} takes its look from a template, and a full run "
                      f"leaves it to that. A design like this one gives it a look of its own:")
            print(show(c, races, child=c.new_race_edid in kids,
                       pinned=c.npc_editorid in scheme.npc_assignments and not (own and own.race)))
        for name in sorted(g for g in args.show if not any(matches(c.npc_editorid, [g]) for c in shown)):
            print(f"# {name}: not furrified in this run (not found, excluded or human)")
        print("# end of --show")


def report_unmatched_designs(r: Run, names):
    """WARNING for each [npcs.X] design the furrifier has no NPC for, saying why: no such NPC, or
    its winning record is one the furrifier doesn't change (another mod made it non-human, say)."""
    if not names:
        return
    from fsftools.load_order import winning_records
    wanted = set(names)
    found = {rec.editor_id: rec for rec in winning_records(r.plugins, 'NPC_', r.order)
             if rec.editor_id in wanted}
    for name in names:
        rec = found.get(name)
        if rec is None:
            print(f"  WARNING: [npcs.{name}] names no NPC in the load order")
            continue
        race = r.plugins.resolve_reference(rec, 'RNAM')
        race_edid = race.editor_id if race is not None else 'no race'
        plugin = rec.plugin.file_path.name if rec.plugin is not None else '?'
        if race_edid in ('HumanRace', 'ChildRace', 'HumanCrowdRace'):
            why = "the furrifier skips it (a crowd NPC, or a skip rule in builtin.toml)"
        else:
            why = f"its winning record ({plugin}) is {race_edid}, not a human NPC"
        print(f"  WARNING: [npcs.{name}]: {why}, so the design isn't used")


def report_scars(changes):
    """INFO: the NPCs' scars their race's [scars] folder has no texture for, by key: dropped, or
    the race's fallback in their place."""
    from collections import Counter
    unset = [c for c in changes if c.no_scars_folder and c.dropped_scars]
    if unset:
        # Not a missing texture: the race doesn't name a scar folder, so every scar goes.
        keys = Counter(key for c in unset for key, _ in c.dropped_scars)
        races = sorted({c.new_race_edid for c in unset})
        print(f"  INFO: {sum(keys.values())} scars dropped, their race has no [scars] in its race "
              f"TOML ({', '.join(races)}): "
              + ', '.join(f'{k} ({n})' for k, n in sorted(keys.items())))
    changes = [c for c in changes if not c.no_scars_folder]
    dropped = Counter(key for c in changes for key, instead in c.dropped_scars if instead is None)
    replaced = Counter((key, instead) for c in changes for key, instead in c.dropped_scars if instead)
    if dropped:
        print(f"  INFO: {sum(dropped.values())} scars dropped, their race's [scars] folder has no "
              f"texture for them: "
              + ', '.join(f'{k} ({n})' for k, n in sorted(dropped.items())))
    if replaced:
        print(f"  INFO: {sum(replaced.values())} scars replaced by their race's fallback: "
              + ', '.join(f'{k} -> {i} ({n})' for (k, i), n in sorted(replaced.items())))


def report_jewelry(changes):
    """INFO: the jewelry pieces the NPCs lost for want of their race's copy, by piece (the copies
    still to make). WARN: a copy that's there but can't be worn, and why."""
    from collections import Counter
    dropped = Counter(piece for c in changes for piece, why in c.dropped_jewelry if why is None)
    wrong = Counter((piece, why) for c in changes for piece, why in c.dropped_jewelry if why)
    if dropped:
        print(f"  INFO: {sum(dropped.values())} jewelry pieces dropped, their race has no copy: "
              + ', '.join(f'{k} ({n})' for k, n in sorted(dropped.items())))
    for (piece, why), n in sorted(wrong.items()):
        print(f"  WARN: {piece} dropped from {n} NPCs: {why}")


def write(r: Run) -> int:
    """The plugin: NPC overrides, outfits with the race's own pieces, the child perk, the crowd.
    Returns how many NPCs were refused."""
    from fsftools.plugin_writer import write_output
    args, races, plugins, data_dir, out_dir = r.args, r.races, r.plugins, r.data_dir, r.out_dir
    changes, crowds = r.changes, r.crowds

    # Masters: Starfield.esm + any race plugins
    masters = ['Starfield.esm']
    for c in races.values():
        if c.plugin not in masters:
            masters.append(c.plugin)
    # Head parts may come from other plugins: kept hair fitted to a race's head from the hair
    # plugin (hair_stage), jewelry from wherever its copy is.
    kept_from = {Path(h.plugin.file_path).name for c in changes for h in c.head_parts
                 if getattr(h, 'plugin', None) is not None}
    for name in [n for n in r.order if n in kept_from]:
        if name.lower() not in (m.lower() for m in masters):
            masters.append(name)
    if args.keep_hair:
        kept = sum(len(c.kept_hair) for c in changes)
        unfitted = sorted({e for c in changes for e in c.unfitted_hair})
        print(f"  Kept hair: {kept - sum(len(c.unfitted_hair) for c in changes)} fitted to "
              f"the race's head; {len(unfitted)} hairs have no fitted copy and stay human")
        if unfitted and args.verbose:
            print('    ' + ', '.join(unfitted))
    report_scars(changes)
    report_jewelry(changes)

    out_path = out_dir / r.out_name
    out_dir.mkdir(parents=True, exist_ok=True)
    test_npcs, crowd_counts, crowd_notes = [], {}, []
    piece_counts, piece_notes = {}, []

    child_races = {c.child_race_editorid for c in races.values() if c.child_race_editorid}

    def perk_strings(plugin):
        from fsftools.string_table import load_all_string_tables
        return load_all_string_tables(data_dir, Path(plugin.file_path).stem)

    def extend(out):
        nonlocal test_npcs, crowd_counts, crowd_notes, piece_counts, piece_notes
        # First: it can add masters, and the crowd records refer to each other by this plugin's
        # own numbering, which a small master added after them would move (OutputPlugin refuses).
        piece_counts, piece_notes = add_race_pieces(out, plugins, r.order, data_dir, list(races))
        if any(c.written and c.new_race_edid in child_races for c in changes):
            from fsftools.race_pieces import incapacitation_override
            perk, note = incapacitation_override(plugins, perk_strings)
            if perk is not None:
                out.add_record(perk)
            else:
                piece_notes.append(note)
        if crowds:
            test_npcs, crowd_counts, crowd_notes = add_crowd(
                out, plugins, r.order, data_dir, crowds, test_npcs=args.crowd_test,
                keep_hair=args.keep_hair, crowd_hair=r.crowd_hair)

    written, errors = write_output(out_path, changes, plugins, masters,
                                   data_dir=data_dir, verbose=args.verbose, extend=extend)
    skeleton = copy_skeleton(plugins, crowds, data_dir, out_dir) if crowds and args.crowd_skeleton else []

    print(f"\nOutfits given the race's own pieces: {piece_counts.get('outfits', 0)} "
          f"(skin {piece_counts.get('skin', 0)}, other {piece_counts.get('other', 0)}). "
          f"Rerun after adding or reordering mods that change outfits.")
    for line in piece_notes:
        print(f"  WARNING: {line}")

    if crowds and crowds.races:
        print(f"\nCrowds: {crowd_counts}")
        for line in crowd_notes:
            print(f"  WARNING: {line}")
        if skeleton:
            print(f"Crowd skeleton: {len(skeleton)} files under {out_dir}")
        else:
            # Vanilla's crowd skeleton is only in a BA2: a loose one at its path is the copy with tails.
            missing = [p for p in crowd_skeleton_paths(plugins, data_dir) if not p.exists()]
            if missing:
                print(f"  WARNING: no crowd skeleton with tail bones in Data ({missing[0]}); "
                      f"copy it with --crowd-skeleton")
    if test_npcs:
        # The game reads bat files from its own folder; a plugin written elsewhere is a test.
        folder = data_dir.parent if out_path.parent == data_dir else out_path.parent
        lines = write_test_batch(folder / 'fsfnpc_crowd.txt', out_path.name, test_npcs, data_dir,
                                 active_order(data_dir, args.plugins_txt))
        print(f"Test NPCs: bat fsfnpc_crowd ({folder / 'fsfnpc_crowd.txt'}): {lines[0]} ...")
    return errors


def bake(r: Run):
    """FaceGen for the NPCs written (--facegen)."""
    if not r.args.facegen:
        return
    from fsftools.facegen import bake_all, split_children
    bakeable, children = split_children([c for c in r.changes if c.written], r.appearances)
    if children:
        print(f"\nFaceGen: {len(children)} children not baked: the game builds a child's face at runtime")
    t2 = time.time()
    try:
        baked, problems = bake_all(bakeable, r.appearances, r.plugins, r.data_dir, r.out_dir,
                                   assets=r.args.assets)
    except ValueError as e:
        raise FurrifyError(f"FaceGen bake stopped: {e}") from e
    print(f"\nFaceGen: baked {baked} of {len(r.changes)} NPCs in {time.time()-t2:.1f}s under {r.out_dir}")
    for line in problems:
        print(f"  WARNING: {line}")


# [run] in the scheme: the flags a usual run takes. Paths are relative to the scheme. What finds
# the scheme itself (--data, --overlay, --scheme, --races, --plugin) can't be in it.
RUN_PATHS = ('out', 'assets', 'log', 'plugins_txt')
RUN_SWITCHES = ('keep_hair', 'hair', 'facegen', 'crowd_skeleton', 'crowd_test', 'ears_fixed', 'verbose')


def with_run_defaults(args, run: dict, base: Path):
    """args with the scheme's [run] filling what the command line left out. Returns args."""
    import difflib
    known = RUN_PATHS + RUN_SWITCHES
    for key, value in (run or {}).items():
        if key not in known:
            close = difflib.get_close_matches(key, known, n=1)
            raise FurrifyError(f"[run] {key} isn't a setting" + (f"; did you mean {close[0]}?" if close else '')
                               + f" [run] takes {', '.join(known)}")
        if key in RUN_PATHS:
            if not isinstance(value, str) or not value:
                raise FurrifyError(f"[run] {key} = {value!r} must be a path")
            if getattr(args, key) is None:
                setattr(args, key, base / value)
        else:
            if not isinstance(value, bool):
                raise FurrifyError(f"[run] {key} = {value!r} must be true or false")
            if getattr(args, key) is None or (key == 'verbose' and not args.verbose):
                setattr(args, key, value)
    for key in RUN_SWITCHES:
        if getattr(args, key) is None:
            setattr(args, key, False)
    # Fitting the hair is for wearing it: --hair alone used to fit it and put it on no one.
    if args.hair:
        args.keep_hair = True
    return args


def matches(edid, globs) -> bool:
    """--only and --show: an EditorID against globs, case-blind as the game's EditorIDs are."""
    return any(fnmatch.fnmatchcase((edid or '').lower(), g.lower()) for g in globs)


def designs_by_npc(scheme, kin, problems):
    """{EditorID: its [npcs] design}. A quest copy is one person: a design on any copy is every
    copy's, and copies designed two ways are a mistake."""
    out = dict(scheme.npcs)
    for lead, members in kin.copies.items():
        designed = {m: scheme.npcs[m] for m in members if m in scheme.npcs}
        if not designed:
            continue
        if len({repr(d) for d in designed.values()}) > 1:
            problems.append(f"{', '.join(sorted(designed))}: copies of one person, designed two ways; "
                            f"design one of them")
            continue
        design = next(iter(designed.values()))
        for m in members:
            out[m] = design
    return out


def kinship_text(kin, assigner, final) -> str:
    """Every surname family and quest-copy group with its members and races, then every child:
    where its race came from. Only NPCs this run assigned (--only narrows it)."""
    lines = []
    print = lines.append            # noqa: A001 -- the listing is text for report.detail

    def race(e):
        return final[e].replace('Race', '') if e in final else None

    print("\nFamilies and quest copies (race: where it came from):")
    for key, members in sorted(kin.groups.items()):
        shown = [m for m in members if m in final]
        if not shown:
            continue
        races = sorted({race(m) for m in shown})
        flag = '  PINS DISAGREE: ' + ', '.join(f'{m}={r}' for m, r in sorted(assigner.split[key].items())) \
            if key in assigner.split else ''
        print(f"  {key} -> {'/'.join(races)} ({assigner.why.get(shown[0], '?')}){flag}")
        print(f"    {', '.join(f'{m} [{race(m)}]' if len(races) > 1 else m for m in shown)}")
    kids = sorted(e for e, p in kin.people.items() if p.child and e in final)
    if kids:
        print("\nChildren:")
        for e in kids:
            where = kin.group_of.get(e) or assigner.why.get(e, '?')
            print(f"  {e} -> {race(e)} ({where})")
    return '\n'.join(lines)


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except KeyboardInterrupt:
        # Every file is written whole or not at all (safe_write), so what's on disk is usable:
        # the files finished before the stop, and the previous run's for the rest.
        print('\nStopped. Files finished before the stop are kept; nothing is half-written.')
        sys.exit(130)
