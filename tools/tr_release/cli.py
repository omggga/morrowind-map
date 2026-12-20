from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.tr_release.model import (
    ReleaseProfile,
    RELEASE_PRODUCTION_SOURCE_PATHS,
    canonical_json_bytes,
    canonical_json_sha256,
    check_source,
    derive_land_topology,
    generate_release_lock,
    load_profile,
)


DEFAULT_PROFILE = Path("config/tr-release.json")
DEFAULT_LOCK = Path("local-data/tr-release/release.lock.json")
PRODUCTION_IMAGE = "morrowind-map-openmw:0.51.0-tr"
ORIGINAL_DATASET_ID = "original-goty-hd"


@dataclass(frozen=True, slots=True)
class Context:
    repo_root: Path
    profile_path: Path
    lock_path: Path
    source_root: Path
    profile: ReleaseProfile
    lock: dict[str, Any]
    work_root: Path | None = None
    public_root: Path | None = None
    baseline_public_root: Path | None = None

    @property
    def workspace(self) -> Path:
        return self.work_root or self.repo_root / "local-data/tr-release"

    @property
    def public(self) -> Path:
        return self.public_root or self.repo_root / "apps/web/public"

    @property
    def baseline_public(self) -> Path:
        return self.baseline_public_root or self.public

    @property
    def dataset_id(self) -> str:
        return str(self.lock["datasetId"])

    @property
    def production_root(self) -> Path:
        return self.workspace / "production" / self.dataset_id

    @property
    def release_root(self) -> Path:
        return self.workspace / "release" / self.dataset_id

    @property
    def catalog_root(self) -> Path:
        return self.workspace / "catalog" / self.dataset_id

    @property
    def candidate_root(self) -> Path:
        return self.workspace / "candidate-manifests/datasets" if self.work_root else self.workspace / "candidate/datasets"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _resolved(repo_root: Path, value: Path) -> Path:
    return value.resolve() if value.is_absolute() else (repo_root / value).resolve()


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
            temporary = Path(stream.name)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _json_output(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, sort_keys=True))


def _assert_future_dataset_id(dataset_id: str, index_path: Path) -> None:
    if index_path.is_symlink() or not index_path.is_file():
        raise FileNotFoundError(f"Active dataset index is missing or unsafe: {index_path}")
    try:
        value = json.loads(index_path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Active dataset index is not valid UTF-8 JSON: {index_path}") from error
    if not isinstance(value, dict) or not isinstance(value.get("datasets"), list):
        raise ValueError("Active dataset index must contain a datasets array")
    identifiers: list[str] = []
    for item in value["datasets"]:
        if not isinstance(item, dict) or not isinstance(item.get("datasetId"), str):
            raise ValueError("Active dataset index contains an invalid dataset entry")
        identifiers.append(item["datasetId"])
    if not 2 <= len(identifiers) <= 6 or identifiers.count(ORIGINAL_DATASET_ID) != 1:
        raise ValueError("Active dataset index must contain two to six maps including Original")
    if dataset_id in identifiers:
        raise ValueError(
            f"TR release datasetId {dataset_id!r} is already active; choose a new versioned id "
            "before check/lock/render"
        )


def _candidate_payload(value: object) -> dict[str, str]:
    return {
        "datasetId": str(getattr(value, "dataset_id")),
        "snapshotId": str(getattr(value, "snapshot_id")),
        "manifest": str(getattr(value, "manifest_path")),
        "index": str(getattr(value, "index_path")),
    }


def _basemap_snapshot(profile: ReleaseProfile, source: Mapping[str, Any]) -> str:
    """Keep the published catalog identity only for the same game content."""
    root = _repo_root() / "apps/web/public/datasets"
    index = json.loads((root / "index.json").read_bytes())
    dataset = profile.dataset_id
    expected_url = f"/datasets/manifests/{dataset}.json"
    if not any(item["datasetId"] == dataset and item["manifestUrl"] == expected_url
               for item in index["datasets"]):
        raise ValueError("A basemap refresh requires an active dataset")
    active = json.loads((root / "manifests" / f"{dataset}.json").read_bytes())
    # The first four catalogs predate nativeZoom. Their original digests
    # include every source tree and release field except the new render scale.
    content = profile.to_dict(include_adopted_snapshot=False)
    identities = set()
    for version in (content, {k: v for k, v in content.items() if k != "nativeZoom"}):
        digest = canonical_json_sha256({"schemaVersion": 1, "profile": version, "source": source})
        identities.add(f"{profile.snapshot_prefix}:{dataset}:{digest[:16]}")
    if profile.adopted_snapshot_id:
        # Poison Song's original catalog predates the versioned profile system.
        if "tr:poison-song-26.08:210d912bab1efdc2" in identities:
            identities.add(profile.adopted_snapshot_id)
    if (active["mapKey"] != profile.map_key or active["datasetId"] != dataset
            or active["release"] != content["release"] or active["snapshotId"] not in identities):
        raise ValueError("Basemap-only rendering cannot change the active release or catalog sources")
    return active["snapshotId"]


def _read_lock(path: Path, profile: ReleaseProfile, *, basemap_only: bool = False) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"Generated TR release lock is missing or unsafe: {path}")
    payload = path.read_bytes()
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"TR release lock is not valid UTF-8 JSON: {path}") from error
    if not isinstance(value, dict):
        raise ValueError("TR release lock must be a JSON object")
    if payload != canonical_json_bytes(value) + b"\n":
        raise ValueError("TR release lock must be canonical JSON with one trailing LF")
    lock_hash = value.get("lockSha256")
    core = {key: item for key, item in value.items() if key != "lockSha256"}
    if lock_hash != canonical_json_sha256(core):
        raise ValueError("TR release lock self-hash does not match its payload")
    if value.get("profile") != profile.to_dict():
        raise ValueError("config/tr-release.json differs from the generated release lock")
    if value.get("datasetId") != profile.dataset_id or value.get("mapKey") != profile.map_key:
        raise ValueError("TR release lock identity differs from config/tr-release.json")
    fingerprint_payload = {
        "schemaVersion": 1,
        "profile": profile.to_dict(include_adopted_snapshot=False),
        "source": value.get("source"),
    }
    fingerprint = canonical_json_sha256(fingerprint_payload)
    derived_snapshot = f"{profile.snapshot_prefix}:{profile.dataset_id}:{fingerprint[:16]}"
    if value.get("profileFingerprint") != fingerprint:
        raise ValueError("TR release lock profile fingerprint is invalid")
    if value.get("derivedSnapshotId") != derived_snapshot:
        raise ValueError("TR release lock derived snapshot is invalid")
    expected_snapshot = (_basemap_snapshot(profile, value["source"]) if basemap_only
                         else profile.adopted_snapshot_id or derived_snapshot)
    if value.get("snapshotId") != expected_snapshot or value.get("basemapOnly", False) != basemap_only:
        raise ValueError("TR release lock snapshot identity is invalid")
    if not isinstance(value.get("renderer"), dict) or not isinstance(value.get("catalog"), dict):
        raise ValueError("TR release lock is incomplete: renderer/catalog contracts are required")
    return value


def _context(args: argparse.Namespace, *, require_lock: bool = True) -> Context:
    repo_root = _repo_root()
    profile_path = _resolved(repo_root, args.profile)
    source_root = _resolved(repo_root, args.source_root)
    lock_path = _resolved(repo_root, args.lock)
    profile = load_profile(profile_path)
    basemap_only = getattr(args, "basemap_only", False)
    if basemap_only:
        if (not args.work_root or not args.public_root or args.command.startswith("catalog-")
                or args.command in {"manifest-build", "release-verify", "activate-local"}
                or (repo_root / "local-data").resolve() not in _resolved(repo_root, args.work_root).parents
                or _resolved(repo_root, args.work_root) not in _resolved(repo_root, args.public_root).parents):
            raise ValueError("Basemap-only stages require an isolated render workspace and candidate")
    else:
        _assert_future_dataset_id(profile.dataset_id, repo_root / "apps/web/public/datasets/index.json")
    lock = _read_lock(lock_path, profile, basemap_only=basemap_only) if require_lock else {}
    work = getattr(args, "work_root", None)
    public = getattr(args, "public_root", None)
    baseline = getattr(args, "baseline_public_root", None)
    return Context(
        repo_root, profile_path, lock_path, source_root, profile, lock,
        _resolved(repo_root, work) if work is not None else None,
        _resolved(repo_root, public) if public is not None else None,
        _resolved(repo_root, baseline) if baseline is not None else None,
    )


def _plugin_paths(
    profile: ReleaseProfile, source_root: Path
) -> tuple[Path, ...]:
    by_filename = {item.filename.casefold(): item for item in profile.required_inputs}
    return tuple(
        source_root / profile.input_relative_path(by_filename[name.casefold()])
        for name in profile.content_files
    )


def _derive_renderer_contract(
    *,
    profile: ReleaseProfile,
    source_root: Path,
    lock_identity: Mapping[str, Any],
) -> dict[str, Any]:
    from tools.land_renderer.tiles import TileGrid
    from tools.openmw_renderer import production

    production.configure_native_zoom(profile.native_zoom)
    cells = production.derive_effective_land_cells(tuple(
        path for path in _plugin_paths(profile, source_root) if path.name in profile.land_content_files
    ))
    topology = derive_land_topology(cells, native_zoom=profile.native_zoom, probe_count=16)
    if topology.native_cross_shard_adjacencies < 16 or len(topology.probes) < 16:
        raise ValueError("TR LAND topology must provide at least 16 cross-shard audit probes")
    production.DATASET_ID = str(lock_identity["datasetId"])
    production.SNAPSHOT_ID = str(lock_identity["snapshotId"])
    production.POISON_WORLD_EXTENT = topology.extent
    production.POISON_SONG_TILE_GRID = TileGrid(
        origin_x=float(topology.origin[0]), origin_y=float(topology.origin[1])
    )
    production.PRODUCTION_SOURCE_PATHS = tuple(
        dict.fromkeys(
            (
                *production.PRODUCTION_SOURCE_PATHS,
                *RELEASE_PRODUCTION_SOURCE_PATHS,
            )
        )
    )
    plan = production.plan_report(cells)
    native = topology.zooms[-1]
    if plan["targetCount"] != native.tile_count or plan["shardCount"] != len(
        topology.shard_centers
    ):
        raise RuntimeError("Generic LAND topology and production plan disagree")
    tile_counts = {str(item.zoom): item.tile_count for item in topology.zooms}
    adjacencies = {
        str(item.zoom): {
            "east": item.east_adjacencies,
            "north": item.north_adjacencies,
        }
        for item in topology.zooms
    }
    scope = {
        "tiles": topology.total_tiles,
        "nativeTiles": native.tile_count,
        "lowerZoomTiles": topology.total_tiles - native.tile_count,
        "shards": len(topology.shard_centers),
        "allFinalAdjacencies": topology.total_adjacencies,
        "nativeAdjacencies": native.adjacencies,
        "nativeCrossShardAdjacencies": topology.native_cross_shard_adjacencies,
        "rawCrossShardProbes": 16,
    }
    return {
        "extent": list(topology.extent),
        "origin": list(topology.origin),
        "resolutions": [
            int(production.POISON_SONG_TILE_GRID.units_per_pixel(zoom))
            for zoom in range(topology.native_zoom + 1)
        ],
        "effectiveCells": topology.effective_cells,
        "cellsSha256": canonical_json_sha256([list(cell) for cell in cells]),
        "planFingerprint": plan["planFingerprint"],
        "tileCounts": tile_counts,
        "adjacencies": adjacencies,
        "scope": scope,
        "pinnedRawProbeIds": list(topology.probes[:2]),
        "producer": {
            "image": PRODUCTION_IMAGE,
            "openmwCommit": production.OPENMW_COMMIT,
            "rendererVersion": production.PRODUCTION_RENDERER_VERSION,
            "rendererFingerprint": production.renderer_fingerprint(_repo_root()),
            "productionSourceFingerprint": production.production_source_fingerprint(
                _repo_root()
            ),
            "presentation": production.production_presentation_contract(),
        },
    }


def _master_exceptions(
    profile: ReleaseProfile, source: Mapping[str, Any]
) -> tuple[dict[str, object], ...]:
    locked = {str(item["id"]): item for item in source["inputs"]}
    return tuple(
        {
            "dependentSha256": locked[item.dependent_input_id]["sha256"],
            "masterSha256": locked[item.master_input_id]["sha256"],
            "advertisedBytes": item.advertised_bytes,
            "actualBytes": item.actual_bytes,
            "reason": item.reason,
        }
        for item in profile.master_size_exceptions
    )


def _validated_world(profile: ReleaseProfile, source_root: Path, source: Mapping[str, Any]):
    """Validate binary structure and dependencies before Docker or rendering work."""
    from tools.catalog_pipeline import poison as catalog
    from tools.catalog_pipeline.tes3 import PluginInput

    inputs = {str(item["filename"]).casefold(): item for item in source["inputs"]}
    plugins = tuple(
        PluginInput(name, source_root / str(inputs[name.casefold()]["relativePath"]),
                    str(inputs[name.casefold()]["sha256"]))
        for name in profile.content_files
    )
    catalog.MASTER_SIZE_EXCEPTIONS = _master_exceptions(profile, source)
    try:
        world = catalog.merge_plugins(plugins)
        catalog._input_audit(world, source_root)
    except ValueError as error:
        raise ValueError(f"Invalid game/mod input in {profile.map_key} load order: {error}") from error
    return world


def _derive_catalog_contract(
    *,
    profile: ReleaseProfile,
    source_root: Path,
    release_lock: Mapping[str, Any],
    extent: Sequence[int],
) -> dict[str, Any]:
    from tools.catalog_pipeline import poison as catalog

    catalog.DATASET_ID = profile.dataset_id
    catalog.SNAPSHOT_ID = str(release_lock["snapshotId"])
    catalog.PLUGIN_REGIONS = profile.plugin_region_map
    catalog.MAP_EXTENT = tuple(int(value) for value in extent)
    world = _validated_world(profile, source_root, release_lock["source"])
    build = catalog.build_catalog(
        world,
        dataset_id=profile.dataset_id,
        snapshot_id=str(release_lock["snapshotId"]),
        plugin_regions=profile.plugin_region_map,
        allowed_regions=profile.catalog_regions,
    )
    diagnostics = catalog._catalog_artifact_metrics(build.locations, build.english)
    if diagnostics.get("allCoordinatesWithinManifestExtent") is not True:
        raise ValueError("Generated catalog contains coordinates outside the derived LAND extent")
    catalog_counts: dict[str, Any] = {}
    for key, value in build.counts.items():
        if key == "byTypeRule" or key not in diagnostics:
            continue
        if diagnostics[key] != value:
            raise ValueError(f"Catalog model/artifact metric mismatch for {key}")
        catalog_counts[key] = value
    region_keys = (
        "entrancesByRegion",
        "interiorPlacesByRegion",
        "namedExteriorPlacesByRegion",
    )
    region_counts = {key: diagnostics[key] for key in region_keys}
    exclusions = {
        **build.dropped,
        "unreachableInteriorCells": world.counts["effectiveInteriorCells"]
        - build.counts["interiorPlaces"],
        "explicitDenylistEntries": 0,
        "automaticTestNameFiltering": False,
    }
    return {
        "worldCounts": world.counts,
        "catalogCounts": catalog_counts,
        "resolutionCounts": build.resolution,
        "regionCounts": region_counts,
        "dropped": build.dropped,
        "exclusions": exclusions,
        "policyFingerprint": build.policy_fingerprint,
        "implementationSha256": catalog._implementation_audit(_repo_root())["sha256"],
    }


def _command_check(args: argparse.Namespace) -> int:
    context = _context(args, require_lock=False)
    audit = check_source(context.profile, context.source_root)
    if getattr(args, "basemap_only", False):
        _basemap_snapshot(context.profile, audit.to_dict())
    _validated_world(context.profile, context.source_root, audit.to_dict())
    _json_output(
        {
            "datasetId": context.profile.dataset_id,
            "profile": str(context.profile_path),
            "source": audit.to_dict(),
            "valid": True,
        }
    )
    return 0


def _command_lock(args: argparse.Namespace) -> int:
    context = _context(args, require_lock=False)
    generated = generate_release_lock(context.profile, context.source_root)
    value = generated.to_dict()
    if getattr(args, "basemap_only", False):
        value["basemapOnly"] = True
        value["snapshotId"] = _basemap_snapshot(context.profile, value["source"])
    renderer = _derive_renderer_contract(
        profile=context.profile,
        source_root=context.source_root,
        lock_identity=value,
    )
    value["renderer"] = renderer
    value["catalog"] = _derive_catalog_contract(
        profile=context.profile,
        source_root=context.source_root,
        release_lock=value,
        extent=renderer["extent"],
    )
    value["lockSha256"] = canonical_json_sha256(value)
    _atomic_write(context.lock_path, canonical_json_bytes(value) + b"\n")
    _json_output(
        {
            "datasetId": context.profile.dataset_id,
            "lock": str(context.lock_path),
            "lockSha256": value["lockSha256"],
            "profileFingerprint": value["profileFingerprint"],
            "snapshotId": value["snapshotId"],
        }
    )
    return 0


def _activate_pipeline(context: Context):
    from tools.tr_release.bootstrap import activate

    return activate(context.profile.to_dict(), context.lock)


def _assert_plan(context: Context, plan_path: Path) -> None:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    expected = context.lock["renderer"]
    if (
        plan.get("datasetId") != context.dataset_id
        or plan.get("snapshotId") != context.lock["snapshotId"]
        or plan.get("planFingerprint") != expected["planFingerprint"]
        or plan.get("targetCount") != expected["scope"]["nativeTiles"]
        or plan.get("shardCount") != expected["scope"]["shards"]
    ):
        raise ValueError("Generated renderer plan does not match release.lock.json")


def _command_plan(args: argparse.Namespace) -> int:
    context = _context(args)
    pipeline = _activate_pipeline(context)
    plan_path = context.production_root / "plan.json"
    result = pipeline.production.main(
        [
            "plan",
            "--source-root",
            str(context.source_root),
            "--output-plan",
            str(plan_path),
        ]
    )
    if result == 0:
        _assert_plan(context, plan_path)
    return int(result)


def _command_renderer_build(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(_activate_pipeline(context).production.main(["build", "--image", PRODUCTION_IMAGE]))


def _command_renderer_smoke(args: argparse.Namespace) -> int:
    context = _context(args)
    production = _activate_pipeline(context).production
    results: dict[str, int] = {}
    controls = context.profile.smoke_centers
    selected = getattr(args, "control", None)
    if selected is not None:
        controls = tuple(control for control in controls if control.id == selected)
        if not controls:
            raise ValueError(f"Unknown smoke control: {selected}")
    provenance = production.resolve_production_provenance(
        repo_root=context.repo_root, source_root=context.source_root, image=PRODUCTION_IMAGE,
    )
    output_root = context.workspace / "smoke" / context.dataset_id / provenance.fingerprint
    for control in controls:
        output = output_root / control.id
        result = int(
            production.main(
                [
                    "smoke",
                    "--source-root",
                    str(context.source_root),
                    "--output",
                    str(output),
                    f"--center={control.cell[0]},{control.cell[1]}",
                    "--image",
                    PRODUCTION_IMAGE,
                    "--provenance-fingerprint", provenance.fingerprint,
                    "--retain-raw",
                ]
            )
        )
        results[control.id] = result
        if result != 0:
            return result
    _json_output({"controls": results, "datasetId": context.dataset_id, "outputRoot": str(output_root), "passes": True})
    return 0


def _command_renderer_render(args: argparse.Namespace) -> int:
    context = _context(args)
    argv = [
        "render",
        "--source-root",
        str(context.source_root),
        "--output",
        str(context.production_root),
        "--image",
        PRODUCTION_IMAGE,
        "--workers",
        str(args.workers),
    ]
    if args.retain_raw:
        argv.append("--retain-raw")
    return int(_activate_pipeline(context).production.main(argv))


def _command_renderer_finalize(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).production.main(
            [
                "finalize",
                "--source-root",
                str(context.source_root),
                "--output",
                str(context.production_root),
                "--image",
                PRODUCTION_IMAGE,
            ]
        )
    )


def _command_renderer_stabilize(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).stabilize.main(
            [
                "--source",
                str(context.production_root),
                "--output",
                str(context.release_root),
                "--workers",
                str(args.workers),
            ]
        )
    )


def _command_renderer_audit(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).audit.main(
            [
                "full",
                "--output",
                str(context.release_root),
                "--source-root",
                str(context.source_root),
                "--image",
                PRODUCTION_IMAGE,
                "--workers",
                str(args.workers),
                "--render-workers",
                str(args.render_workers),
            ]
        )
    )


def _command_dataset_validate(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).publish.main(
            ["--source-root", str(context.release_root), "validate", "--require-quality"]
        )
    )


def _command_dataset_prepare(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).publish.main(
            [
                "--source-root",
                str(context.release_root),
                "prepare",
                "--public-root",
                str(context.public / "datasets/generated"),
                "--metadata-root",
                str(context.public / "datasets/metadata" / context.dataset_id),
                "--copy-mode",
                args.copy_mode,
            ]
        )
    )


def _command_catalog_build(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).catalog.main(
            [
                "build",
                "--source-root",
                str(context.source_root),
                "--output",
                str(context.catalog_root),
            ]
        )
    )


def _command_catalog_validate(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).catalog.main(
            ["validate", "--source", str(context.catalog_root)]
        )
    )


def _command_catalog_prepare(args: argparse.Namespace) -> int:
    context = _context(args)
    return int(
        _activate_pipeline(context).catalog.main(
            [
                "prepare",
                "--source",
                str(context.catalog_root),
                "--public-root",
                str(context.public / "datasets/generated"),
                "--metadata-root",
                str(context.public / "datasets/metadata"),
            ]
        )
    )


def _candidate_arguments(context: Context) -> dict[str, object]:
    return {
        "profile": context.profile.to_dict(),
        "lock": context.lock,
        "generated_root": context.public / "datasets/generated",
        "metadata_root": context.public / "datasets/metadata",
        "active_datasets_root": context.baseline_public / "datasets",
        "candidate_root": context.candidate_root,
    }


def _command_manifest_build(args: argparse.Namespace) -> int:
    from tools.tr_release.candidate import build_candidate

    context = _context(args)
    result = build_candidate(**_candidate_arguments(context))
    _json_output(_candidate_payload(result))
    return 0


def _command_release_verify(args: argparse.Namespace) -> int:
    from tools.tr_release.candidate import verify_candidate

    context = _context(args)
    actual_source = check_source(context.profile, context.source_root).to_dict()
    if actual_source != context.lock["source"]:
        raise ValueError("Current TR source differs from release.lock.json")
    renderer = _derive_renderer_contract(
        profile=context.profile,
        source_root=context.source_root,
        lock_identity=context.lock,
    )
    if renderer != context.lock["renderer"]:
        raise ValueError("Current LAND plan/topology differs from release.lock.json")
    result = verify_candidate(**_candidate_arguments(context))
    _json_output(
        {
            "candidate": _candidate_payload(result),
            "datasetId": context.dataset_id,
            "lockSha256": context.lock["lockSha256"],
            "valid": True,
        }
    )
    return 0


def _command_activate(args: argparse.Namespace) -> int:
    from tools.tr_release.candidate import activate_candidate

    context = _context(args)
    result = activate_candidate(**_candidate_arguments(context))
    _json_output(_candidate_payload(result))
    return 0


def _command_activate_local(args: argparse.Namespace) -> int:
    """Activate only an isolated preview; published activation keeps its full gates."""
    from tools.tr_release.candidate import _atomic_write as write_candidate_bytes, verify_candidate

    context = _context(args)
    if context.work_root is None or context.public_root is None or context.baseline_public_root is None:
        raise ValueError("Local activation requires --work-root, --public-root and --baseline-public-root")
    published = (context.repo_root / "apps/web/public").resolve()
    public = context.public.resolve()
    work = context.workspace.resolve()
    if public == published or published in public.parents or public in published.parents:
        raise ValueError("Local activation cannot modify the published public tree")
    if work == public or work not in public.parents:
        raise ValueError("Local activation public root must be inside its work root")
    baseline = context.baseline_public.resolve()
    if baseline == public or baseline in public.parents or public in baseline.parents:
        raise ValueError("Local activation requires a separate immutable baseline")
    baseline_index = (baseline / "datasets/index.json").read_bytes()
    bundle = verify_candidate(**_candidate_arguments(context))
    if (baseline / "datasets/index.json").read_bytes() != baseline_index:
        raise ValueError("Local baseline changed during candidate verification")
    index_payload = bundle._verified_index_bytes
    manifest_payload = bundle._verified_manifest_bytes
    if not index_payload or not manifest_payload:
        raise RuntimeError("Candidate verification did not retain exact activation bytes")
    output = public / "datasets"
    current_index = (output / "index.json").read_bytes()
    if current_index not in (baseline_index, index_payload):
        raise ValueError("Local candidate index differs from its baseline or verified release")
    index = json.loads(index_payload)
    for entry in index["datasets"]:
        if entry["datasetId"] == bundle.dataset_id:
            continue
        relative = Path(entry["manifestUrl"].removeprefix("/datasets/"))
        if (output / relative).read_bytes() != (baseline / "datasets" / relative).read_bytes():
            raise ValueError("An unchanged manifest differs from its immutable baseline")
    write_candidate_bytes(output / "manifests" / f"{bundle.dataset_id}.json", manifest_payload, boundary=output)
    write_candidate_bytes(output / "index.json", index_payload, boundary=output)
    _json_output(_candidate_payload(bundle))
    return 0


def activate_after_gates() -> int:
    """Internal activation entry point used only by the full workflow orchestrator."""

    return _command_activate(
        argparse.Namespace(
            profile=DEFAULT_PROFILE,
            lock=DEFAULT_LOCK,
            source_root=_repo_root() / "local-data/inputs",
        )
    )


def _parser() -> argparse.ArgumentParser:
    repo_root = _repo_root()
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    common.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    common.add_argument("--work-root", type=Path)
    common.add_argument("--public-root", type=Path)
    common.add_argument("--baseline-public-root", type=Path)
    common.add_argument("--basemap-only", action="store_true")
    common.add_argument("--source-root", type=Path, default=repo_root / "local-data/inputs")
    parser = argparse.ArgumentParser(description="Tamriel Rebuilt release workflow")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in (
        "check",
        "lock",
        "plan",
        "renderer-build",
        "renderer-smoke",
        "renderer-finalize",
        "dataset-validate",
        "catalog-build",
        "catalog-validate",
        "catalog-prepare",
        "manifest-build",
        "release-verify",
        "activate-local",
    ):
        subparsers.add_parser(name, parents=[common])
    subparsers.choices["renderer-smoke"].add_argument("--control")
    for name in ("renderer-render", "renderer-stabilize"):
        command = subparsers.add_parser(name, parents=[common])
        command.add_argument("--workers", type=int, default=2 if name != "renderer-stabilize" else 4)
    render = subparsers.choices["renderer-render"]
    render.add_argument("--retain-raw", action="store_true")
    audit = subparsers.add_parser("renderer-audit", parents=[common])
    audit.add_argument("--workers", type=int, default=4)
    audit.add_argument("--render-workers", type=int, default=2)
    prepare = subparsers.add_parser("dataset-prepare", parents=[common])
    prepare.add_argument("--copy-mode", choices=("auto", "copy"), default="auto")
    return parser


_COMMANDS = {
    "check": _command_check,
    "lock": _command_lock,
    "plan": _command_plan,
    "renderer-build": _command_renderer_build,
    "renderer-smoke": _command_renderer_smoke,
    "renderer-render": _command_renderer_render,
    "renderer-finalize": _command_renderer_finalize,
    "renderer-stabilize": _command_renderer_stabilize,
    "renderer-audit": _command_renderer_audit,
    "dataset-validate": _command_dataset_validate,
    "dataset-prepare": _command_dataset_prepare,
    "catalog-build": _command_catalog_build,
    "catalog-validate": _command_catalog_validate,
    "catalog-prepare": _command_catalog_prepare,
    "manifest-build": _command_manifest_build,
    "release-verify": _command_release_verify,
    "activate-local": _command_activate_local,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return int(_COMMANDS[args.command](args))


if __name__ == "__main__":
    sys.exit(main())
