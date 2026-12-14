import "./console-to-stderr";

import { writeFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

import { Config } from "../vendor/OpenFrontIO/src/core/configuration/Config";
import { DoomsdayClockExecution } from "../vendor/OpenFrontIO/src/core/execution/DoomsdayClockExecution";
import { Executor } from "../vendor/OpenFrontIO/src/core/execution/ExecutionManager";
import { NationExecution } from "../vendor/OpenFrontIO/src/core/execution/NationExecution";
import { RecomputeRailClusterExecution } from "../vendor/OpenFrontIO/src/core/execution/RecomputeRailClusterExecution";
import { WinCheckExecution } from "../vendor/OpenFrontIO/src/core/execution/WinCheckExecution";
import { ImprovedHardExecution } from "./improvedHardBehavior";
import {
  BODY_ORDER_TARGETS,
  EXTERNAL_BEHAVIOR,
  ExternalExecution,
} from "./externalBehavior";
import {
  Difficulty,
  Game,
  GameMapSize,
  GameMapType,
  GameMode,
  GameType,
  Nation,
  Player,
  PlayerInfo,
  PlayerType,
  Relation,
  UnitType,
} from "../vendor/OpenFrontIO/src/core/game/Game";
import { createGame } from "../vendor/OpenFrontIO/src/core/game/GameImpl";
import { createNationsForGame } from "../vendor/OpenFrontIO/src/core/game/NationCreation";
import {
  genTerrainFromBin,
  MapManifest,
} from "../vendor/OpenFrontIO/src/core/game/TerrainMapLoader";
import { PseudoRandom } from "../vendor/OpenFrontIO/src/core/PseudoRandom";
import { simpleHash } from "../vendor/OpenFrontIO/src/core/Util";
import {
  GameConfig,
  GameStartInfo,
  StampedIntent,
} from "../vendor/OpenFrontIO/src/core/Schemas";

const GAME_ID = "ENGINE01";
const CLIENT_ID = "ENGINECL";
const PLAYER_ID = "engine-agent-human";
const PLAYER_NAME = "Agent";
const MAX_ADVANCE = 100_000;
const MAX_SPAWN_TICKS = 10;
const MAX_NATIONS = 100;
const MAX_SPAWN_ATTEMPTS = 10_000;
const MAX_TRIBES = 500;
// State-hash cadence for replay tapes (decision-aligned): mirrors the
// native singleplayer record, which stores hashes every 100 turns.
const HASH_EVERY_TICKS = 50;
// Production schema bound for build/upgrade `amount` (Game.ts).
const MAX_UPGRADE_AMOUNT = 50;

const DIFFICULTIES: Record<string, Difficulty> = {
  easy: Difficulty.Easy,
  medium: Difficulty.Medium,
  hard: Difficulty.Hard,
  impossible: Difficulty.Impossible,
  // New nation difficulty: Hard economy (every vendor read sees
  // Difficulty.Hard) with custom decision logic (see useImprovedHard).
  "improved-hard": Difficulty.Hard,
};

// Replay tapes feed the archived-GameRecord converter, whose schema only
// accepts gameID matching /^[A-Za-z0-9]{8}$/. Single identity: the sim RNG
// seeds from the taped id (tapeGameId applied at start), because client
// replays only ever see the taped id. Raw ids that already fit pass
// through unchanged (ENGINE01); anything else maps to FNV-1a hex (mirrored
// in Python: tests/test_replay_fidelity.py::_fnv1a32_hex).
const TAPE_GAME_ID_RE = /^[A-Za-z0-9]{8}$/;

function tapeGameId(raw: string): string {
  if (TAPE_GAME_ID_RE.test(raw)) {
    return raw;
  }
  let hash = 0x811c9dc5;
  for (const byte of new TextEncoder().encode(raw)) {
    hash ^= byte;
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

// In-engine agent policy module shape: the harness-bundled candidate must
// export an EvolvingPolicy class (decide) and a projectOverview projector.
// Loaded fresh per game (one worker process per episode); failures throw
// fail-closed so a bad bundle aborts the game instead of playing silent.
async function loadPolicyModule(policyPath: unknown): Promise<{
  decide: (overview: unknown) => unknown;
  projectOverview: (snapshot: unknown) => unknown;
}> {
  if (typeof policyPath !== "string" || policyPath.length === 0) {
    throw new Error(
      `invalid policyPath: expected a non-empty bundle path, got ${JSON.stringify(policyPath)}`,
    );
  }
  const resolved = path.isAbsolute(policyPath)
    ? policyPath
    : path.resolve(policyPath);
  try {
    await readFile(resolved, "utf8");
  } catch {
    throw new Error(
      `invalid policyPath: cannot read bundle ${JSON.stringify(policyPath)}`,
    );
  }
  let module: Record<string, unknown>;
  try {
    module = (await import(pathToFileURL(resolved).href)) as Record<
      string,
      unknown
    >;
  } catch (error) {
    throw new Error(
      `invalid policyPath: cannot import bundle ${JSON.stringify(policyPath)}: ${error}`,
    );
  }
  const factory = module["EvolvingPolicy"];
  if (typeof factory !== "function") {
    throw new Error("invalid policy bundle: no EvolvingPolicy export");
  }
  let instance: unknown;
  try {
    instance = new (factory as new () => unknown)();
  } catch (error) {
    throw new Error(`invalid policy bundle: construction failed: ${error}`);
  }
  const decide = (instance as { decide?: unknown })["decide"];
  if (typeof decide !== "function") {
    throw new Error("invalid policy bundle: EvolvingPolicy has no decide");
  }
  const projectOverview = module["projectOverview"];
  if (typeof projectOverview !== "function") {
    throw new Error("invalid policy bundle: no projectOverview export");
  }
  // Bind: the harness calls policy.decide as a detached function, which
  // would lose the instance `this` private methods live on.
  const bound = (instance as { decide: (overview: unknown) => unknown }).decide.bind(
    instance,
  );
  return {
    decide: bound,
    projectOverview: projectOverview as (snapshot: unknown) => unknown,
  };
}

interface NationState {
  id: string;
  name: string;
  type: string;
  troops: number;
  gold: string;
  tiles: number;
  alive: boolean;
  immune: boolean;
  borders_human: boolean;
  incoming_troops: number;
  relation: string;
  betrayals: number;
}

interface AttackState {
  id: string;
  attacker: string;
  target: string | null;
  troops: number;
  retreating: boolean;
}

interface IncomingAttackState {
  attacker: string;
  troops: number;
  retreating: boolean;
}

interface TribeState {
  id: string;
  name: string;
  type: "tribe";
  troops: number;
  tiles: number;
  alive: boolean;
  borders_human: boolean;
  incoming_troops: number;
}

interface BoatState {
  id: string;
  troops: number;
}

interface BoatTargetState {
  x: number;
  y: number;
  owner: string;
  troops: number | null;
  tiles: number | null;
}

interface UnitState {
  id: string;
  type: string;
  level: number;
  x: number;
  y: number;
  troops: number;
  under_construction: boolean;
}

interface AllianceState {
  id: string;
  name: string;
}

interface EmbargoState {
  id: string;
  name: string;
}

// Human build-menu parity: the PlayerBuildable set (BuildMenus structures +
// buildable attacks + transport ships, which already have their own tools).
const BUILDABLE: Record<string, UnitType> = {
  city: UnitType.City,
  "defense-post": UnitType.DefensePost,
  "sam-launcher": UnitType.SAMLauncher,
  "missile-silo": UnitType.MissileSilo,
  port: UnitType.Port,
  factory: UnitType.Factory,
  "atom-bomb": UnitType.AtomBomb,
  "hydrogen-bomb": UnitType.HydrogenBomb,
  mirv: UnitType.MIRV,
  warship: UnitType.Warship,
};

interface Snapshot {
  status: string;
  gameId: string;
  tick: number;
  inSpawnPhase: boolean;
  width: number;
  height: number;
  winner: string | null;
  tribes: number;
  tribe_list: TribeState[];
  boats: BoatState[];
  warships: {
    id: string;
    level: number;
    health: number;
    max_health: number | null;
    x: number;
    y: number;
  }[];
  boat_targets: BoatTargetState[];
  units: UnitState[];
  alliances: AllianceState[];
  alliance_requests: { incoming: string[]; outgoing: string[] };
  embargoes: EmbargoState[];
  attacks: AttackState[];
  incoming_attacks: IncomingAttackState[];
  nations: NationState[];
  human: {
    id: string;
    name: string;
    smallID: number;
    troops: number;
    maxTroops: number;
    alive: boolean;
    neutralBorder: boolean;
    buildSites: Record<string, { x: number; y: number }[]>;
    nextCosts: Record<string, string>;
    gold: string;
    tiles: number;
    spawnTile: { x: number; y: number } | null;
    hash: number;
  };
}

// Small read-only observation for one nation (RL sandbox). Mirrors the
// snapshot's nation fields so obs and tape agree on names and numbers.
interface NationObs {
  tick: number;
  inSpawnPhase: boolean;
  winner: string | null;
  me: {
    name: string;
    tiles: number;
    troops: number;
    maxTroops: number;
    alive: boolean;
    incomingTroops: number;
    outgoingAttacks: number;
  };
  others: {
    name: string;
    tiles: number;
    troops: number;
    alive: boolean;
    bordersMe: boolean;
    incomingTroops: number;
  }[];
  // Tribe roster for the farming phase: stable 1-based "tribe-N" labels in
  // snapshot order, plus the tribe-tribe adjacency graph for peel-order
  // targeting (annex-ready tribes first, then front-minimizing kills).
  // `enclosed` mirrors the engine's surround test (PlayerExecution):
  // every border-tile neighbor is ours (no TN, water, edge, or other
  // players) — enclosed tribes die to a token poke via cluster deletion
  // plus the <100-tile flip, so they sort ahead of density order.
  tribes: {
    id: string;
    name: string;
    troops: number;
    tiles: number;
    alive: boolean;
    bordersMe: boolean;
    enclosed: boolean;
    incomingTroops: number;
  }[];
  tribeGraph: Record<string, string[]>;
}

// Annex test mirroring the engine's surround rule (PlayerExecution
// surroundedBySamePlayer/isSurrounded): a tribe is enclosed by `me` when
// every neighbor of every border tile is owned by `me` — no neutral land,
// water, map edge, or other players. Only border tiles are scanned (not
// the full tile set): exact except pathological map-corner pockets, where
// the consequence is just a token poke that sieges normally.
function isEnclosedBy(game: Game, me: Player, tribe: Player): boolean {
  if (tribe.numTilesOwned() === 0) {
    return false;
  }
  const map = game.map();
  const myID = me.smallID();
  const nbuf: number[] = [0, 0, 0, 0];
  for (const tile of tribe.borderTiles()) {
    if (map.isOnEdgeOfMap(tile) || map.isOceanShore(tile)) {
      return false;
    }
    const n = map.neighbors4(tile, nbuf);
    for (let i = 0; i < n; i++) {
      if (map.ownerID(nbuf[i]) !== myID) {
        return false;
      }
    }
  }
  return true;
}

class EngineSession {
  private game: Game | null = null;
  private executor: Executor | null = null;
  private nationIDs: string[] = [];
  private tribeIDs: string[] = [];
  // Per-nation decision logic in nationIDs order ("production" /
  // "improved-hard" / "external"); taped into the roster so replays
  // reproduce duels.
  private nationBehaviors: string[] = [];
  // Live handles of externally-driven nations, parallel to nationIDs (null
  // for production/improved-hard entries); nation_order enqueues through
  // these, so injected orders and the autopilot share one drain rule.
  private externalExecs: (ExternalExecution | null)[] = [];
  // Every injected fight order, stamped at injection time and taped into
  // the record: replays preload them into the playback execution, which is
  // what makes external tapes replay bit-for-bit.
  private externalOrderLog: {
    tick: number;
    nation: number;
    targetID: string;
    targetName: string;
    troops: number;
  }[] = [];
  // Human player id, drawn from the seeded RNG at boot exactly like
  // GameRunner (humans first, then nations): identical ids and identical
  // downstream RNG stream, so tapes replay bit-for-bit in the real client.
  private humanID: string = PLAYER_ID;
  // Replay tape: every stamped human intent, bucketed per executed game
  // tick exactly like the production server archives turns. Observer-only:
  // recording never adds, alters, or delays an intent.
  private pendingIntents: StampedIntent[] = [];
  private turns: {
    turnNumber: number;
    intents: StampedIntent[];
    hash?: number;
  }[] = [];
  private mapDir: string = "";
  private recordStartedAt: number = 0;
  private recordConfig: Record<string, unknown> = {};
  // Game id for this session: drives the seeded RNG at boot and is taped
  // into the record. Set by start(), defaults to the legacy constant.
  private gameId: string = GAME_ID;
  // In-engine agent policy (P0 TS port): a loaded EvolvingPolicy module
  // plus its overview projector. Set by start() when policyPath is given;
  // null keeps the harness-driven Python path. Fresh per episode because a
  // new worker process boots per game.
  private policy: {
    decide: (overview: unknown) => unknown;
    projectOverview: (snapshot: unknown) => unknown;
  } | null = null;

  private submit(intent: StampedIntent): void {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    this.pendingIntents.push({ ...intent });
    game.addExecution(executor.createExec(intent));
  }

  private recordTick(game?: Game): void {
    const intents = this.pendingIntents;
    this.pendingIntents = [];
    const turnNumber = this.turns.length;
    // State hash every HASH_EVERY_TICKS: the archive-replay tripwire.
    // The client verifies replay hashes against these and raises desync
    // instead of silently simulating a skewed world (e.g. after a
    // gameId/label mismatch). Same sum as GameImpl.hash (private):
    // identical player order, identical value. start() records spawn
    // ticks before this.game is stored, so it passes the game in.
    if (turnNumber % HASH_EVERY_TICKS === 0) {
      const live = game ?? this.requireGame();
      let hash = 1;
      for (const player of live.allPlayers()) {
        hash += player.hash();
      }
      this.turns.push({ turnNumber, intents, hash });
    } else {
      this.turns.push({ turnNumber, intents });
    }
  }

  async start(
    mapDir: string,
    spawnX: number | null,
    spawnY: number | null,
    nations: number = 0,
    difficulty: string = "easy",
    mapSize: string = "full",
    tribes: number = 0,
    gameId: string | null = null,
    policyPath: string | null = null,
    nationBehaviors: string[] | null = null,
  ): Promise<Snapshot> {
    if (this.game !== null) {
      throw new Error("engine already started");
    }
    // Per-game id drives every seeded RNG (nation draws, tribe stream,
    // random-spawn fallback) and is taped into the record. Null keeps the
    // legacy constant; same id + same spawn replays the same world.
    let gid = GAME_ID;
    if (gameId !== null && gameId !== undefined) {
      if (typeof gameId !== "string" || !/^[A-Za-z0-9_-]{1,32}$/.test(gameId)) {
        throw new Error(
          `invalid gameId: expected 1-32 [A-Za-z0-9_-] chars, got ${JSON.stringify(gameId)}`,
        );
      }
      gid = gameId;
    }
    // Single identity: the sim RNG seeds from the taped id, because client
    // replays only ever see the taped id (schema-constrained). Worlds whose
    // raw id already fits are unchanged (ENGINE01 passes through).
    gid = tapeGameId(gid);
    this.gameId = gid;
    // In-engine policy: load the pre-bundled ESM module (the harness
    // bundles + validates the candidate before the eval). Fail-closed:
    // a bad bundle aborts the game, surfacing as a policy error.
    if (policyPath !== null && policyPath !== undefined) {
      this.policy = await loadPolicyModule(policyPath);
    }
    if (
      typeof nations !== "number" ||
      !Number.isInteger(nations) ||
      nations < 0 ||
      nations > MAX_NATIONS
    ) {
      throw new Error(
        `invalid nations: expected an integer in [0, ${MAX_NATIONS}], got ${nations}`,
      );
    }
    const difficultyValue = DIFFICULTIES[difficulty];
    if (difficultyValue === undefined) {
      throw new Error(
        `invalid difficulty: expected one of easy/medium/hard/impossible, got ${difficulty}`,
      );
    }
    // The improved-hard difficulty keeps Hard economy everywhere in vendor
    // code (it maps to Difficulty.Hard above) but swaps the decision logic:
    // derive the behavior from the difficulty string, no side channel.
    const useImprovedHard = difficulty === "improved-hard";
    // Per-nation decision logic (duels + RL sandbox): null plays every
    // nation on the game difficulty; otherwise one
    // "production"/"improved-hard"/"external" entry per nation, in spawn
    // order, taped into the roster so replays reproduce the game instead
    // of running one logic for all nations.
    const uniformBehavior = useImprovedHard ? "improved-hard" : "production";
    let behaviorOfNation: string[];
    if (nationBehaviors === null || nationBehaviors === undefined) {
      behaviorOfNation = Array<string>(nations).fill(uniformBehavior);
    } else {
      if (
        !Array.isArray(nationBehaviors) ||
        nationBehaviors.length !== nations ||
        !nationBehaviors.every(
          (b) => b === "production" || b === "improved-hard" || b === EXTERNAL_BEHAVIOR,
        )
      ) {
        throw new Error(
          `invalid nationBehaviors: expected ${nations} "production"/"improved-hard"/"external" entries, got ${JSON.stringify(nationBehaviors)}`,
        );
      }
      behaviorOfNation = [...nationBehaviors];
    }
    if (
      typeof tribes !== "number" ||
      !Number.isInteger(tribes) ||
      tribes < 0 ||
      tribes > MAX_TRIBES
    ) {
      throw new Error(
        `invalid tribes: expected an integer in [0, ${MAX_TRIBES}], got ${tribes}`,
      );
    }

    const manifest = JSON.parse(
      await readFile(path.join(mapDir, "manifest.json"), "utf8"),
    ) as MapManifest;
    // Production resolution rule (TerrainMapLoader.loadTerrainMap): Normal
    // plays full-res; Compact plays map4x with manifest/additional nation
    // coordinates halved. "full" keeps the fixture behavior (map.bin +
    // map4x mini) for fast unit tests; "compact" is the real online small.
    if (mapSize !== "full" && mapSize !== "compact") {
      throw new Error(
        `invalid mapSize: expected "full" or "compact", got ${JSON.stringify(mapSize)}`,
      );
    }
    const compact = mapSize === "compact";
    if (compact) {
      for (const nation of manifest.nations ?? []) {
        if (nation.coordinates !== undefined) {
          nation.coordinates = [
            Math.floor(nation.coordinates[0] / 2),
            Math.floor(nation.coordinates[1] / 2),
          ];
        }
      }
      for (const nation of manifest.additionalNations ?? []) {
        if (nation.coordinates !== undefined) {
          nation.coordinates = [
            Math.floor(nation.coordinates[0] / 2),
            Math.floor(nation.coordinates[1] / 2),
          ];
        }
      }
    }
    const mainMeta = compact ? manifest.map4x : manifest.map;
    const mainBinName = compact ? "map4x.bin" : "map.bin";
    const miniMeta = compact ? manifest.map16x : manifest.map4x;
    const miniBinName = compact ? "map16x.bin" : "map4x.bin";
    const mapBin = new Uint8Array(await readFile(path.join(mapDir, mainBinName)));
    const map4xBin = new Uint8Array(await readFile(path.join(mapDir, miniBinName)));

    const gameMap = await genTerrainFromBin(mainMeta, mapBin);
    const miniGameMap = await genTerrainFromBin(miniMeta, map4xBin);

    // Human spawn: explicit tile, or seeded random land when null (real maps
    // have no single safe coordinate — (50,50) is ocean on Britannia).
    let spawnTileX = spawnX;
    let spawnTileY = spawnY;
    if (spawnTileX === null || spawnTileY === null) {
      const rng = new PseudoRandom(simpleHash(`${gid}:spawn`));
      let placed = false;
      for (let attempt = 0; attempt < MAX_SPAWN_ATTEMPTS; attempt++) {
        const x = rng.nextInt(0, gameMap.width());
        const y = rng.nextInt(0, gameMap.height());
        if (gameMap.isLand(gameMap.ref(x, y))) {
          spawnTileX = x;
          spawnTileY = y;
          placed = true;
          break;
        }
      }
      if (!placed) {
        throw new Error("could not find a land spawn tile");
      }
    }

    // Same required GameConfig fields production fills; no defaults are applied
    // because Config reads the object directly. startingGold is intentionally
    // left unset to match the production schema default (0n).
    // Resolve the manifest name by enum VALUE ("The Box" -> TheBox): key
    // lookup misses names with spaces and silently falls back to Asia, which
    // only changes the tribe-name theme client replays resolve — the sim is
    // unaffected, but the tape must agree with the replay (see TribeSpawner).
    const gameMapType =
      (Object.values(GameMapType) as string[]).includes(manifest.name)
        ? (manifest.name as GameMapType)
        : GameMapType.Asia;
    const gameConfig = {
      gameMap: gameMapType,
      gameMapSize: compact ? GameMapSize.Compact : GameMapSize.Normal,
      gameMode: GameMode.FFA,
      gameType: GameType.Singleplayer,
      difficulty: difficultyValue,
      nations: nations > 0 ? nations : "disabled",
      donateGold: false,
      donateTroops: false,
      bots: tribes,
      infiniteGold: false,
      infiniteTroops: false,
      instantBuild: false,
      randomSpawn: false,
    } as GameConfig;

    const config = new Config(gameConfig, null, false);
    this.recordConfig = { ...gameConfig };
    this.recordStartedAt = Date.now();
    // Mirror GameRunner.createGameRunner exactly: one seeded RNG, humans
    // first (their ids consume the first draws), then nations. Any other
    // order splits the RNG stream and tapes stop replaying.
    const random = new PseudoRandom(simpleHash(gid));
    const humans = [
      new PlayerInfo(
        PLAYER_NAME,
        PlayerType.Human,
        CLIENT_ID,
        random.nextID(),
        false,
        null,
        [],
        null,
      ),
    ];
    this.humanID = humans[0].id;
    // Production nation creation: random picks from the manifest nations,
    // procedurally generated names beyond that (spawn cells undefined, so
    // SpawnExecution places them randomly — the HumansVsNations path).
    const nationObjs: Nation[] =
      nations > 0
        ? createNationsForGame(
            { config: gameConfig } as GameStartInfo,
            manifest.nations ?? [],
            manifest.additionalNations ?? [],
            humans.length,
            random,
          )
        : [];
    const game = createGame(humans, nationObjs, gameMap, miniGameMap, config);
    const executor = new Executor(game, gid, CLIENT_ID, []);
    // Mirror GameRunner.init execution order and conditions, except custom
    // nationBehavior replaces the vendor NationExecution per nation (same
    // Nation players, names, spawns and difficulty economy — only the
    // decision logic differs).
    if (game.config().spawnNations()) {
      nationObjs.forEach((nation, index) => {
        if (behaviorOfNation[index] === "improved-hard") {
          game.addExecution(new ImprovedHardExecution(gid, nation));
          this.externalExecs.push(null);
        } else if (behaviorOfNation[index] === EXTERNAL_BEHAVIOR) {
          const exec = new ExternalExecution(gid, nation);
          game.addExecution(exec);
          this.externalExecs.push(exec);
        } else {
          game.addExecution(new NationExecution(gid, nation));
          this.externalExecs.push(null);
        }
      });
    }
    if (game.config().bots() > 0) {
      game.addExecution(...executor.spawnTribes(game.config().bots()));
    }
    game.addExecution(new WinCheckExecution());
    if (game.config().doomsdayClockConfig().enabled) {
      game.addExecution(new DoomsdayClockExecution());
    }
    if (!game.config().isUnitDisabled(UnitType.Factory)) {
      game.addExecution(new RecomputeRailClusterExecution(game.railNetwork()));
    }

    // Production intent path: Executor builds the SpawnExecution the same way a
    // live turn would. Singleplayer + Human makes the spawn end the spawn phase,
    // and SpawnExecution itself queues the production PlayerExecution.
    const spawnIntent = {
      type: "spawn",
      clientID: CLIENT_ID,
      tile: game.ref(spawnTileX as number, spawnTileY as number),
    } as StampedIntent;
    // start() runs before this.game is stored, so submit() (which needs the
    // stored handle) cannot be used here: tape the intent and add it direct.
    this.pendingIntents = [];
    this.turns = [];
    this.pendingIntents.push({ ...spawnIntent });
    game.addExecution(executor.createExec(spawnIntent));
    // GameImpl double-buffers executions: a newly added execution is init()ed at
    // the tail of one tick and only tick()s on the next. So drive the real
    // production loop until the spawn phase actually ends rather than guessing a
    // tick count. (Singleplayer blocks forever on inSpawnPhase if the spawn
    // intent never lands, hence the guard.) Nations queue their own
    // SpawnExecution during the phase but only land after it, so keep driving
    // until every nation has spawned too.
    this.nationIDs = nationObjs.map((n) => n.playerInfo.id);
    this.nationBehaviors = behaviorOfNation;
    this.mapDir = mapDir;
    let guard = 0;
    while (
      (game.inSpawnPhase() || !this.allSpawned(game)) &&
      guard < MAX_SPAWN_TICKS
    ) {
      game.executeNextTick();
      this.recordTick(game);
      guard++;
    }
    if (game.inSpawnPhase()) {
      throw new Error("spawn phase did not end after the spawn intent");
    }
    if (!this.allSpawned(game)) {
      throw new Error("not all nations spawned after the spawn phase");
    }

    this.game = game;
    this.executor = executor;
    this.tribeIDs = [];
    this.refreshTribeIDs(game);
    return this.snapshot("started");
  }

  query(): Snapshot {
    return this.snapshot("ok");
  }

  saveRecord(): {
    gameId: string;
    mapDir: string;
    ticks: number;
    startedAt: number;
    gameConfig: Record<string, unknown>;
    players: { id: string; name: string; kind: string; behavior?: string }[];
    externalOrders: {
      tick: number;
      nation: number;
      targetID: string;
      targetName: string;
      troops: number;
    }[];
    turns: { turnNumber: number; intents: StampedIntent[]; hash?: number }[];
    path: string | null;
  } {
    const record = this.buildRecord();
    const recordPath = this.writeRecordFile(record);
    return { ...record, path: recordPath };
  }

  flushRecord(): {
    path: string | null;
    ticks: number;
    gameId: string;
  } {
    // Per-decision capture: the full tape stays on disk (record.json) and
    // only metadata crosses the pipe. Returning every turn on every
    // decision would push tens of MB per call on 400-tribe games and
    // stall the harness; nothing harness-side reads the tape inline.
    const game = this.requireGame();
    const record = this.buildRecord();
    return {
      path: this.writeRecordFile(record),
      ticks: game.ticks(),
      gameId: this.gameId,
    };
  }

  private buildRecord(): {
    gameId: string;
    mapDir: string;
    ticks: number;
    startedAt: number;
    gameConfig: Record<string, unknown>;
    players: { id: string; name: string; kind: string; behavior?: string }[];
    externalOrders: {
      tick: number;
      nation: number;
      targetID: string;
      targetName: string;
      troops: number;
    }[];
    turns: { turnNumber: number; intents: StampedIntent[]; hash?: number }[];
  } {
    const game = this.requireGame();
    const players: { id: string; name: string; kind: string; behavior?: string }[] =
      [];
    const human = game.player(this.humanID);
    players.push({ id: this.humanID, name: human.name(), kind: "human" });
    this.nationIDs.forEach((id, index) => {
      players.push({
        id,
        name: game.hasPlayer(id) ? game.player(id).name() : id,
        kind: "nation",
        behavior: this.nationBehaviors[index] ?? "production",
      });
    });
    for (const p of game.players()) {
      if (p.id() === this.humanID || this.nationIDs.includes(p.id())) continue;
      players.push({ id: p.id(), name: p.name(), kind: "tribe" });
    }
    return {
      // this.gameId is already the taped id (sim and label share one
      // identity); tapeGameId here is a no-op guard for older callers.
      gameId: tapeGameId(this.gameId),
      mapDir: this.mapDir,
      ticks: game.ticks(),
      startedAt: this.recordStartedAt,
      gameConfig: this.recordConfig,
      players,
      // Injected fight orders in injection order; replays preload them into
      // the playback execution (see ExternalExecution).
      externalOrders: [...this.externalOrderLog],
      turns: this.turns,
    };
  }

  private writeRecordFile(record: Record<string, unknown>): string | null {
    const dir = process.env.OPENFRONT_RECORD_DIR;
    if (!dir) {
      return null;
    }
    const recordPath = path.join(dir, "record.json");
    writeFileSync(recordPath, JSON.stringify(record));
    return recordPath;
  }

  advance(ticks: number): Snapshot {
    if (!Number.isInteger(ticks) || ticks <= 0 || ticks > MAX_ADVANCE) {
      throw new Error(
        `invalid advance: expected an integer in [1, ${MAX_ADVANCE}], got ${ticks}`,
      );
    }
    const game = this.requireGame();
    for (let i = 0; i < ticks; i++) {
      game.executeNextTick();
      this.recordTick();
    }
    return this.snapshot("ok");
  }

  decide(): Snapshot & {
    outcomes: { ok: boolean; status?: string; error?: string }[];
  } {
    // One in-engine policy decision: project the overview, run the loaded
    // policy, and submit its orders through the same issue* path the
    // harness commands use. Rejected orders are skipped per-order exactly
    // like apply_orders (acceptance, not landing, is the contract); a
    // non-list decide output throws so the harness counts a policy error.
    const game = this.requireGame();
    if (this.policy === null) {
      throw new Error("no policy loaded: pass policyPath to start");
    }
    const overview = this.policy.projectOverview(this.snapshot("ok"));
    let raw: unknown;
    try {
      raw = this.policy.decide(overview);
    } catch (error) {
      throw new Error(`policy decide failed: ${error}`);
    }
    if (!Array.isArray(raw)) {
      throw new Error("policy decide must return an order list");
    }
    const player = game.player(this.humanID);
    const outcomes: { ok: boolean; status?: string; error?: string }[] = [];
    for (const order of raw) {
      if (order === null || typeof order !== "object") {
        continue;
      }
      const kind = (order as { kind?: unknown }).kind;
      try {
        if (kind === "attack") {
          const { target, percent } = order as {
            target?: unknown;
            percent?: unknown;
          };
          // Slider contract mirror of session._check_percent (1..100 int).
          if (
            typeof percent !== "number" ||
            !Number.isInteger(percent) ||
            percent < 1 ||
            percent > 100
          ) {
            throw new Error(
              `invalid attack percent: expected an integer in [1, 100], got ${JSON.stringify(percent)}`,
            );
          }
          // Live-client troops mirror of session._attack_troops.
          this.issueAttack(target, (player.troops() * percent) / 100);
          outcomes.push({ ok: true, status: "attack-ordered" });
        } else if (kind === "build") {
          const { unit, x, y } = order as {
            unit?: unknown;
            x?: unknown;
            y?: unknown;
          };
          this.issueBuild(unit, x, y);
          outcomes.push({ ok: true, status: "build-ordered" });
        } else {
          outcomes.push({
            ok: false,
            error: `unknown kind ${JSON.stringify(kind)}`,
          });
        }
      } catch (error) {
        outcomes.push({
          ok: false,
          error: error instanceof Error ? error.message : String(error),
        });
      }
    }
    return { ...this.snapshot("ok"), outcomes };
  }

  private collectTribeIDs(game: Game): string[] {
    // Tribe players are Bot type; nations and the human are excluded by type.
    // Sorted for stable tribe-N numbering across snapshots.
    return game
      .players()
      .filter((p) => p.type() === PlayerType.Bot)
      .map((p) => p.id())
      .sort();
  }

  private refreshTribeIDs(game: Game): void {
    // Tribes can spawn late and die mid-game. Numbers stay stable: the initial
    // population is sorted, late newcomers append at the end (never shifting
    // existing numbers), and the dead keep their slots (projected via the
    // hasPlayer guard, attacks on them reject).
    for (const id of this.collectTribeIDs(game)) {
      if (!this.tribeIDs.includes(id)) {
        this.tribeIDs.push(id);
      }
    }
  }

  attack(target: unknown, troops: unknown): Snapshot {
    this.issueAttack(target, troops);
    return this.snapshot("ok");
  }

  private issueAttack(target: unknown, troops: unknown): void {
    // Intent-issuing core shared by the attack command and the in-engine
    // policy: same target resolution, same troops contract, same
    // production submit path. Throws on invalid input (the policy loop
    // skips rejected orders exactly like apply_orders).
    // "expand" conquers adjacent neutral land (production path: an attack
    // intent with a null targetID resolves to TerraNullius — this is how
    // live clients expand). "nation-N" targets a nation player, "tribe-N" a
    // neutral tribe player; both ride the same AttackExecution path.
    let targetID: string | null;
    if (target === "expand") {
      targetID = null;
    } else if (typeof target === "string" && /^nation-\d+$/.test(target)) {
      const index = Number.parseInt(target.slice("nation-".length), 10) - 1;
      if (index < 0 || index >= this.nationIDs.length) {
        throw new Error(
          `invalid attack target: no such nation ${JSON.stringify(target)}`,
        );
      }
      targetID = this.nationIDs[index];
    } else if (typeof target === "string" && /^tribe-\d+$/.test(target)) {
      const index = Number.parseInt(target.slice("tribe-".length), 10) - 1;
      if (index < 0 || index >= this.tribeIDs.length) {
        throw new Error(
          `invalid attack target: no such tribe ${JSON.stringify(target)}`,
        );
      }
      targetID = this.tribeIDs[index];
    } else {
      throw new Error(
        `invalid attack target: expected "expand", "nation-N" or "tribe-N", got ${JSON.stringify(target)}`,
      );
    }
    // Production contract (Schemas.ts AttackIntentSchema): troops is a
    // float >= 0 — the live client sends attackRatio * troops() raw. There
    // is no upper bound here; AttackExecution clamps to owner troops.
    if (
      typeof troops !== "number" ||
      !Number.isFinite(troops) ||
      troops < 0
    ) {
      throw new Error(
        `invalid attack troops: expected a non-negative number, got ${JSON.stringify(troops)}`,
      );
    }
    // Production intent path, the same one live turns take through
    // Executor.createExec: the stamped intent becomes an AttackExecution.
    const attackIntent = {
      type: "attack",
      clientID: CLIENT_ID,
      targetID,
      troops,
    } as StampedIntent;
    this.submit(attackIntent);
  }

  nationOrder(nation: unknown, target: unknown, troops: unknown): Snapshot {
    // RL sandbox: inject one fight order into an externally-driven nation.
    // The order is queued (NOT executed immediately) and taped into the
    // record; the execution drains it on a later tick through the same rule
    // replays use, so live and replay agree by construction. Fail-closed:
    // non-external nations, self-targets, unknown targets and dead
    // owners are rejected before anything is queued or taped.
    const game = this.requireGame();
    if (
      typeof nation !== "number" ||
      !Number.isInteger(nation) ||
      nation < 0 ||
      nation >= this.nationIDs.length
    ) {
      throw new Error(
        `invalid nation: expected an integer in [0, ${this.nationIDs.length}), got ${JSON.stringify(nation)}`,
      );
    }
    if (this.nationBehaviors[nation] !== EXTERNAL_BEHAVIOR) {
      throw new Error(
        `invalid nation: nation ${nation} is ${this.nationBehaviors[nation] ?? "production"}, not external`,
      );
    }
    const owner = game.player(this.nationIDs[nation]);
    if (!owner.isAlive()) {
      throw new Error(`invalid nation: nation ${nation} is not alive`);
    }
    // Tribe farming (phase 2): "tribe-N" reuses the 1-based roster
    // numbering from the snapshot's tribe_list. Tribes can spawn late, so
    // refresh the roster before resolving. The taped order stores the raw
    // targetID, so tribe orders replay through the same preload path as
    // nation orders — no bridge change.
    let targetID: string;
    let targetName: string;
    if (typeof target === "string" && /^nation-\d+$/.test(target)) {
      const index = Number.parseInt(target.slice("nation-".length), 10) - 1;
      if (index < 0 || index >= this.nationIDs.length) {
        throw new Error(
          `invalid order target: no such nation ${JSON.stringify(target)}`,
        );
      }
      if (index === nation) {
        throw new Error("invalid order target: nation cannot attack itself");
      }
      targetID = this.nationIDs[index];
      targetName = game.hasPlayer(targetID)
        ? game.player(targetID).name()
        : target;
    } else if (typeof target === "string" && /^tribe-\d+$/.test(target)) {
      this.refreshTribeIDs(game);
      const index = Number.parseInt(target.slice("tribe-".length), 10) - 1;
      if (index < 0 || index >= this.tribeIDs.length) {
        throw new Error(
          `invalid order target: no such tribe ${JSON.stringify(target)}`,
        );
      }
      targetID = this.tribeIDs[index];
      targetName = game.hasPlayer(targetID)
        ? game.player(targetID).name()
        : target;
    } else {
      throw new Error(
        `invalid order target: expected "nation-N" or "tribe-N", got ${JSON.stringify(target)}`,
      );
    }
    // Production troops contract (AttackIntentSchema float >= 0);
    // AttackExecution clamps to owner troops, so oversize orders are legal.
    if (
      typeof troops !== "number" ||
      !Number.isFinite(troops) ||
      troops < 0
    ) {
      throw new Error(
        `invalid order troops: expected a non-negative number, got ${JSON.stringify(troops)}`,
      );
    }
    const tick = game.ticks();
    const exec = this.externalExecs[nation];
    if (exec === null || exec === undefined) {
      throw new Error(`invalid nation: nation ${nation} has no live handle`);
    }
    exec.enqueue({ tick, nation, targetID, troops });
    this.externalOrderLog.push({
      tick,
      nation,
      targetID,
      targetName,
      troops,
    });
    return this.snapshot("ok");
  }

  nationBody(nation: unknown, body: unknown): Snapshot {
    // RL sandbox: switch an externally-driven nation's autopilot body.
    // The switch is queued as a reserved 0-troop body-switch order (see
    // BODY_ORDER_TARGETS in externalBehavior.ts) and taped into the record,
    // so replays reproduce the switch through the same drain rule as every
    // other injection. Fail-closed like nation_order: non-external, dead
    // and unknown nations are rejected before anything is queued or taped.
    const game = this.requireGame();
    if (
      typeof nation !== "number" ||
      !Number.isInteger(nation) ||
      nation < 0 ||
      nation >= this.nationIDs.length
    ) {
      throw new Error(
        `invalid nation: expected an integer in [0, ${this.nationIDs.length}), got ${JSON.stringify(nation)}`,
      );
    }
    if (this.nationBehaviors[nation] !== EXTERNAL_BEHAVIOR) {
      throw new Error(
        `invalid nation: nation ${nation} is ${this.nationBehaviors[nation] ?? "production"}, not external`,
      );
    }
    const targetID = BODY_ORDER_TARGETS[String(body)];
    if (targetID === undefined) {
      throw new Error(
        `invalid body: expected ${Object.keys(BODY_ORDER_TARGETS)
          .map((name) => JSON.stringify(name))
          .join(" or ")}, got ${JSON.stringify(body)}`,
      );
    }
    if (!game.player(this.nationIDs[nation]).isAlive()) {
      throw new Error(`invalid nation: nation ${nation} is not alive`);
    }
    const exec = this.externalExecs[nation];
    if (exec === null || exec === undefined) {
      throw new Error(`invalid nation: nation ${nation} has no live handle`);
    }
    const tick = game.ticks();
    exec.enqueue({ tick, nation, targetID, troops: 0 });
    this.externalOrderLog.push({
      tick,
      nation,
      targetID,
      targetName: `body:${String(body)}`,
      troops: 0,
    });
    return this.snapshot("ok");
  }

  tileInfo(x: unknown, y: unknown): {
    x: number;
    y: number;
    terrain: string;
    owner: string;
  } {
    // Read-only tile lookup for pre-order checks (e.g. is this nuke aimed
    // at our own territory?). Owner uses the same labels as every tool.
    const game = this.requireGame();
    if (
      typeof x !== "number" ||
      typeof y !== "number" ||
      !Number.isInteger(x) ||
      !Number.isInteger(y) ||
      !game.isValidCoord(x, y)
    ) {
      throw new Error(
        `invalid tile: expected integer (x, y) inside ${game.width()}x${game.height()}, got ${JSON.stringify([x, y])}`,
      );
    }
    const tile = game.ref(x, y);
    const owner = game.owner(tile);
    const label = owner.isPlayer()
      ? this.labelForPlayerID((owner as Player).id())
      : "terra-nullius";
    return {
      x,
      y,
      terrain: game.isWater(tile)
        ? "water"
        : game.isLand(tile)
          ? "land"
          : "impassable",
      owner: label,
    };
  }

  nationObserve(nation: unknown): NationObs {    // RL sandbox: small read-only observation for one nation (any behavior;
    // observing is side-effect free). Mirrors the snapshot's nation fields
    // so obs and tape agree on names and numbers.
    const game = this.requireGame();
    if (
      typeof nation !== "number" ||
      !Number.isInteger(nation) ||
      nation < 0 ||
      nation >= this.nationIDs.length
    ) {
      throw new Error(
        `invalid nation: expected an integer in [0, ${this.nationIDs.length}), got ${JSON.stringify(nation)}`,
      );
    }
    this.refreshTribeIDs(game);
    const me = game.player(this.nationIDs[nation]);
    const winner = game.getWinner();
    const roster = this.tribeIDs.map((id, index) => ({
      label: `tribe-${index + 1}`,
      id,
    }));
    const tribes = roster.map(({ label, id }) => {
      if (!game.hasPlayer(id)) {
        return {
          id: label,
          name: "fallen tribe",
          troops: 0,
          tiles: 0,
          alive: false,
          bordersMe: false,
          enclosed: false,
          incomingTroops: 0,
        };
      }
      const tribe = game.player(id);
      const alive = tribe.isAlive();
      const bordersMe = alive && me.sharesBorderWith(tribe);
      return {
        id: label,
        name: tribe.name(),
        troops: tribe.troops(),
        tiles: tribe.numTilesOwned(),
        alive,
        bordersMe,
        enclosed: bordersMe && isEnclosedBy(game, me, tribe),
        incomingTroops: tribe
          .incomingAttacks()
          .filter((attack) => !attack.retreating())
          .reduce((sum, attack) => sum + attack.troops(), 0),
      };
    });
    // Tribe-tribe adjacency over the stable roster labels. Pairwise border
    // checks (n=20: 190 pairs; n=100: ~5k) — cheap at small N, re-measure
    // before scaling to 400-tribe arenas.
    const tribeGraph: Record<string, string[]> = {};
    for (const { label } of roster) {
      tribeGraph[label] = [];
    }
    const live = roster.filter(
      ({ id }) => game.hasPlayer(id) && game.player(id).isAlive(),
    );
    for (let i = 0; i < live.length; i++) {
      for (let j = i + 1; j < live.length; j++) {
        const a = game.player(live[i].id);
        const b = game.player(live[j].id);
        if (a.sharesBorderWith(b)) {
          tribeGraph[live[i].label].push(live[j].label);
          tribeGraph[live[j].label].push(live[i].label);
        }
      }
    }
    return {
      tick: game.ticks(),
      inSpawnPhase: game.inSpawnPhase(),
      winner:
        winner === null
          ? null
          : typeof winner === "string"
            ? winner
            : typeof (winner as { name?: unknown }).name === "function"
              ? (winner as { name: () => string }).name()
              : null,
      me: {
        name: me.name(),
        tiles: me.numTilesOwned(),
        troops: me.troops(),
        maxTroops: game.config().maxTroops(me),
        alive: me.isAlive(),
        incomingTroops: me
          .incomingAttacks()
          .filter((attack) => !attack.retreating())
          .reduce((sum, attack) => sum + attack.troops(), 0),
        outgoingAttacks: me.outgoingAttacks().length,
      },
      others: this.nationIDs
        .filter((_, index) => index !== nation)
        .map((id) => {
          const other = game.player(id);
          return {
            name: other.name(),
            tiles: other.numTilesOwned(),
            troops: other.troops(),
            alive: other.isAlive(),
            bordersMe: me.sharesBorderWith(other),
            incomingTroops: other
              .incomingAttacks()
              .filter((attack) => !attack.retreating())
              .reduce((sum, attack) => sum + attack.troops(), 0),
          };
        }),
      tribes,
      tribeGraph,
    };
  }

  cancelAttack(attackID: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    // Production path: a cancel_attack intent becomes a RetreatExecution,
    // the same one a human retreat button press takes.
    const live = game.player(this.humanID).outgoingAttacks();
    if (typeof attackID !== "string" || !live.some((a) => a.id() === attackID)) {
      throw new Error(
        `invalid attack id: no such outgoing attack ${JSON.stringify(attackID)}`,
      );
    }
    const cancelIntent = {
      type: "cancel_attack",
      clientID: CLIENT_ID,
      attackID,
    } as StampedIntent;
    this.submit(cancelIntent);
    return this.snapshot("ok");
  }

  boatAttack(x: unknown, y: unknown, troops: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    // Production path: a boat intent becomes a TransportShipExecution, the
    // same one a human boat-attack order takes. The engine itself validates
    // the destination tile; here we only check integer bounds.
    for (const [label, value, max] of [
      ["x", x, game.width()],
      ["y", y, game.height()],
    ] as const) {
      if (
        typeof value !== "number" ||
        !Number.isInteger(value) ||
        value < 0 ||
        value >= max
      ) {
        throw new Error(
          `invalid boat destination ${label}: expected an integer in [0, ${max}), got ${JSON.stringify(value)}`,
        );
      }
    }
    // Same production contract as AttackIntentSchema: BoatAttackIntentSchema
    // troops is a float >= 0 (attackRatio * troops()).
    if (
      typeof troops !== "number" ||
      !Number.isFinite(troops) ||
      troops < 0
    ) {
      throw new Error(
        `invalid boat troops: expected a non-negative number, got ${JSON.stringify(troops)}`,
      );
    }
    const boatIntent = {
      type: "boat",
      clientID: CLIENT_ID,
      dst: game.ref(x as number, y as number),
      troops,
    } as StampedIntent;
    this.submit(boatIntent);
    return this.snapshot("ok");
  }

  cancelBoat(unitID: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    // Production path: a cancel_boat intent becomes a BoatRetreatExecution.
    // The schema wants a numeric unit id, so resolve the boat first.
    const boats = game.player(this.humanID).units([UnitType.TransportShip]);
    const wanted = String(unitID);
    const boat = boats.find((b) => String(b.id()) === wanted);
    if (
      (typeof unitID !== "string" && typeof unitID !== "number") ||
      boat === undefined
    ) {
      throw new Error(
        `invalid boat id: no such transport ship ${JSON.stringify(unitID)}`,
      );
    }
    const cancelIntent = {
      type: "cancel_boat",
      clientID: CLIENT_ID,
      unitID: boat.id(),
    } as StampedIntent;
    this.submit(cancelIntent);
    return this.snapshot("ok");
  }

  buildUnit(
    unit: unknown,
    x: unknown,
    y: unknown,
    rocketDirectionUp: unknown = undefined,
    amount: unknown = undefined,
  ): Snapshot {
    this.issueBuild(unit, x, y, rocketDirectionUp, amount);
    return this.snapshot("ok");
  }

  private issueBuild(
    unit: unknown,
    x: unknown,
    y: unknown,
    rocketDirectionUp: unknown = undefined,
    amount: unknown = undefined,
  ): void {
    const game = this.requireGame();
    // Production path: a build_unit intent becomes a ConstructionExecution,
    // the same one a human build-menu click takes. Structures need owned
    // land, nukes take the target tile, warships need water access — the
    // engine validates all of it; here we check the menu allowlist, integer
    // bounds and the optional client fields (nuke direction, stack amount).
    if (typeof unit !== "string" || !(unit in BUILDABLE)) {
      throw new Error(
        `invalid build unit: expected one of ${Object.keys(BUILDABLE).join(", ")}, got ${JSON.stringify(unit)}`,
      );
    }
    // JSON has no undefined: absent optional fields arrive as null.
    if (rocketDirectionUp != null && typeof rocketDirectionUp !== "boolean") {
      throw new Error(
        `invalid rocketDirectionUp: expected a boolean, got ${JSON.stringify(rocketDirectionUp)}`,
      );
    }
    if (amount != null) {
      if (
        typeof amount !== "number" ||
        !Number.isInteger(amount) ||
        amount < 1 ||
        amount > MAX_UPGRADE_AMOUNT
      ) {
        throw new Error(
          `invalid build amount: expected an integer in [1, ${MAX_UPGRADE_AMOUNT}], got ${JSON.stringify(amount)}`,
        );
      }
    }
    for (const [label, value, max] of [
      ["x", x, game.width()],
      ["y", y, game.height()],
    ] as const) {
      if (
        typeof value !== "number" ||
        !Number.isInteger(value) ||
        value < 0 ||
        value >= max
      ) {
        throw new Error(
          `invalid build ${label}: expected an integer in [0, ${max}), got ${JSON.stringify(value)}`,
        );
      }
    }
    const buildIntent = {
      type: "build_unit",
      clientID: CLIENT_ID,
      unit: BUILDABLE[unit],
      tile: game.ref(x as number, y as number),
      ...(rocketDirectionUp == null ? {} : { rocketDirectionUp }),
      ...(amount == null ? {} : { amount }),
    } as StampedIntent;
    this.submit(buildIntent);
  }

  upgradeUnit(unitID: unknown, amount: unknown = undefined): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    // Production path: an upgrade_structure intent, same as the human
    // upgrade button. The numeric unit id resolves against live human units.
    const wanted = String(unitID);
    const target = game
      .player(this.humanID)
      .units()
      .find((u) => String(u.id()) === wanted);
    if (
      (typeof unitID !== "string" && typeof unitID !== "number") ||
      target === undefined
    ) {
      throw new Error(
        `invalid unit id: no such human unit ${JSON.stringify(unitID)}`,
      );
    }
    if (amount != null) {
      if (
        typeof amount !== "number" ||
        !Number.isInteger(amount) ||
        amount < 1 ||
        amount > MAX_UPGRADE_AMOUNT
      ) {
        throw new Error(
          `invalid upgrade amount: expected an integer in [1, ${MAX_UPGRADE_AMOUNT}], got ${JSON.stringify(amount)}`,
        );
      }
    }
    const upgradeIntent = {
      type: "upgrade_structure",
      clientID: CLIENT_ID,
      unit: target.type(),
      unitId: target.id(),
      ...(amount == null ? {} : { amount }),
    } as StampedIntent;
    this.submit(upgradeIntent);
    return this.snapshot("ok");
  }

  deleteUnit(unitID: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    // Production path: a delete_unit intent, same as the human delete button.
    const wanted = String(unitID);
    const target = game
      .player(this.humanID)
      .units()
      .find((u) => String(u.id()) === wanted);
    if (
      (typeof unitID !== "string" && typeof unitID !== "number") ||
      target === undefined
    ) {
      throw new Error(
        `invalid unit id: no such human unit ${JSON.stringify(unitID)}`,
      );
    }
    const deleteIntent = {
      type: "delete_unit",
      clientID: CLIENT_ID,
      unitId: target.id(),
    } as StampedIntent;
    this.submit(deleteIntent);
    return this.snapshot("ok");
  }

  private resolveDiploTarget(target: unknown): string {
    // Diplomacy addresses nations and tribes by their adapter labels; the
    // production intents take internal player ids (MappedID).
    const game = this.requireGame();
    this.refreshTribeIDs(game);
    if (typeof target === "string" && /^nation-\d+$/.test(target)) {
      const index = Number.parseInt(target.slice("nation-".length), 10) - 1;
      if (index < 0 || index >= this.nationIDs.length) {
        throw new Error(
          `invalid diplomacy target: no such nation ${JSON.stringify(target)}`,
        );
      }
      return this.nationIDs[index];
    }
    if (typeof target === "string" && /^tribe-\d+$/.test(target)) {
      const index = Number.parseInt(target.slice("tribe-".length), 10) - 1;
      if (index < 0 || index >= this.tribeIDs.length) {
        throw new Error(
          `invalid diplomacy target: no such tribe ${JSON.stringify(target)}`,
        );
      }
      return this.tribeIDs[index];
    }
    throw new Error(
      `invalid diplomacy target: expected "nation-N" or "tribe-N", got ${JSON.stringify(target)}`,
    );
  }

  private labelForPlayerID(id: string): string {
    const nation = this.nationIDs.indexOf(id);
    if (nation >= 0) return `nation-${nation + 1}`;
    const tribe = this.tribeIDs.indexOf(id);
    if (tribe >= 0) return `tribe-${tribe + 1}`;
    if (id === this.humanID) return "human";
    return id;
  }

  allianceRequest(target: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    const intent = {
      type: "allianceRequest",
      clientID: CLIENT_ID,
      recipient: this.resolveDiploTarget(target),
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  allianceReject(requestor: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    // Reject answers an INCOMING pending request; with none from this
    // requestor there is nothing to answer, so reject early.
    const wanted = this.resolveDiploTarget(requestor);
    const pending = game
      .player(this.humanID)
      .incomingAllianceRequests()
      .some((r) => r.requestor().id() === wanted);
    if (!pending) {
      throw new Error(
        `invalid alliance reject: no incoming request from ${JSON.stringify(requestor)}`,
      );
    }
    const intent = {
      type: "allianceReject",
      clientID: CLIENT_ID,
      requestor: wanted,
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  allianceExtend(target: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    const intent = {
      type: "allianceExtension",
      clientID: CLIENT_ID,
      recipient: this.resolveDiploTarget(target),
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  breakAlliance(target: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    const intent = {
      type: "breakAlliance",
      clientID: CLIENT_ID,
      recipient: this.resolveDiploTarget(target),
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  embargo(target: unknown, action: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    if (action !== "start" && action !== "stop") {
      throw new Error(
        `invalid embargo action: expected "start" or "stop", got ${JSON.stringify(action)}`,
      );
    }
    const intent = {
      type: "embargo",
      clientID: CLIENT_ID,
      targetID: this.resolveDiploTarget(target),
      action,
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  private checkDonationAmount(kind: string, amount: unknown): number {
    // Production schemas take floats (DonateGoldIntentSchema /
    // DonateTroopIntentSchema: zb.float({min: 0})); the client refuses only
    // amounts <= 0.
    if (
      typeof amount !== "number" ||
      !Number.isFinite(amount) ||
      amount <= 0
    ) {
      throw new Error(
        `invalid ${kind} amount: expected a positive number, got ${JSON.stringify(amount)}`,
      );
    }
    return amount;
  }

  donateGold(target: unknown, amount: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    const intent = {
      type: "donate_gold",
      clientID: CLIENT_ID,
      recipient: this.resolveDiploTarget(target),
      gold: this.checkDonationAmount("gold", amount),
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  donateTroops(target: unknown, amount: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    const intent = {
      type: "donate_troops",
      clientID: CLIENT_ID,
      recipient: this.resolveDiploTarget(target),
      troops: this.checkDonationAmount("troops", amount),
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  grid(step: unknown): {
    tick: number;
    step: number;
    cols: number;
    rows: number;
    cells: string;
    legend: Record<string, string>;
    nations: { id: string; name: string }[];
  } {
    const game = this.requireGame();
    const gameMap = game.map();
    // Read-only ownership sample: no intents, no game mutation — the same
    // board any observer sees, downsampled for cheap capture.
    if (typeof step !== "number" || !Number.isInteger(step) || step < 4) {
      throw new Error(`invalid grid step: ${JSON.stringify(step)}`);
    }
    const w = game.width();
    const h = game.height();
    const cols = Math.ceil(w / step);
    const rows = Math.ceil(h / step);
    const pool = (
      "abcdfgijklmnpqrsuvwxyzABCDFGIJKMNPQRSUVWXYZ*#+/=%@?"
    ).split("");
    const nationChar = new Map<string, string>();
    this.nationIDs.forEach((id, index) => {
      nationChar.set(id, pool[index % pool.length]);
    });
    const legend: Record<string, string> = {
      ".": "water",
      " ": "land",
      H: "human",
      T: "tribe",
    };
    for (const [id, char] of nationChar) {
      legend[char] = id;
    }
    let cells = "";
    let runChar = "";
    let runLen = 0;
    const flush = () => {
      if (runLen === 0) return;
      cells += runLen === 1 ? runChar : `${runChar}${runLen}`;
      runChar = "";
      runLen = 0;
    };
    for (let gy = 0; gy < rows; gy++) {
      for (let gx = 0; gx < cols; gx++) {
        const ref = gameMap.ref(gx * step, gy * step);
        const owner = game.owner(ref) as unknown as {
          isPlayer?: () => boolean;
          id?: string | (() => string);
        };
        let char: string;
        if (typeof owner.isPlayer === "function" && owner.isPlayer()) {
          const raw = owner.id;
          const id = String(typeof raw === "function" ? raw.call(owner) : raw);
          if (id === this.humanID) char = "H";
          else if (nationChar.has(id)) char = nationChar.get(id) as string;
          else char = "T";
        } else {
          char = gameMap.isLand(ref) ? " " : ".";
        }
        if (char === runChar) {
          runLen++;
        } else {
          flush();
          runChar = char;
          runLen = 1;
        }
      }
    }
    flush();
    return {
      tick: game.ticks(),
      step,
      cols,
      rows,
      cells,
      legend,
      nations: this.nationIDs.map((id) => ({
        id,
        name: game.hasPlayer(id) ? game.player(id).name() : id,
      })),
    };
  }

  moveWarship(unitIDs: unknown, x: unknown, y: unknown): Snapshot {
    const game = this.requireGame();
    const executor = this.requireExecutor();
    // Production path: a move_warship intent becomes a
    // MoveWarshipExecution, the same one a human patrol order takes (the
    // intent carries a fleet: MoveWarshipIntentSchema.unitIds). The engine
    // validates the water component; here we check every id resolves to a
    // live human warship and the tile bounds.
    if (!Array.isArray(unitIDs) || unitIDs.length === 0) {
      throw new Error(
        `invalid warship ids: expected a non-empty array, got ${JSON.stringify(unitIDs)}`,
      );
    }
    const live = game.player(this.humanID).units([UnitType.Warship]);
    const ships = unitIDs.map((unitID) => {
      if (typeof unitID !== "string" && typeof unitID !== "number") {
        throw new Error(
          `invalid warship id: no such human warship ${JSON.stringify(unitID)}`,
        );
      }
      const ship = live.find((u) => String(u.id()) === String(unitID));
      if (ship === undefined) {
        throw new Error(
          `invalid warship id: no such human warship ${JSON.stringify(unitID)}`,
        );
      }
      return ship;
    });
    for (const [label, value, max] of [
      ["x", x, game.width()],
      ["y", y, game.height()],
    ] as const) {
      if (
        typeof value !== "number" ||
        !Number.isInteger(value) ||
        value < 0 ||
        value >= max
      ) {
        throw new Error(
          `invalid patrol ${label}: expected an integer in [0, ${max}), got ${JSON.stringify(value)}`,
        );
      }
    }
    const intent = {
      type: "move_warship",
      clientID: CLIENT_ID,
      unitIds: ships.map((ship) => ship.id()),
      tile: game.ref(x as number, y as number),
    } as StampedIntent;
    this.submit(intent);
    return this.snapshot("ok");
  }

  private requireGame(): Game {
    if (this.game === null) {
      throw new Error("engine not started");
    }
    return this.game;
  }

  private requireExecutor(): Executor {
    if (this.executor === null) {
      throw new Error("engine not started");
    }
    return this.executor;
  }

  private allSpawned(game: Game): boolean {
    return this.nationIDs.every(
      (id) => game.hasPlayer(id) && game.player(id).hasSpawned(),
    );
  }

  // Coastal landing spots reachable by transport ship. Candidates are found
  // by tracing cardinal rays from a sample of the human's shore tiles (the
  // agent has no terrain coordinates, so without this list boat orders would
  // be unaimable guesses), then filtered against the engine's own landing
  // rule: the candidate must sit on land owned by an attackable player or
  // terra nullius and its water component must touch the human's coast
  // (same criterion SpatialQuery.closestReachableShore uses, which is what
  // TransportShipExecution calls). Unreachable or friendly entries are
  // dropped instead of being offered as silent no-ops.
  private boatTargets(game: Game, player: Player): BoatTargetState[] {
    const shores = Array.from(player.borderTiles()).filter((t) =>
      game.isShore(t),
    );
    if (shores.length === 0) return [];
    const reachableComponents = new Set<number>();
    for (const tile of player.borderTiles()) {
      if (!game.isLand(tile) || !game.isShore(tile)) continue;
      const component = game.getWaterComponent(tile);
      if (component !== null) reachableComponents.add(component);
    }
    if (reachableComponents.size === 0) return [];
    const directions: [number, number][] = [
      [0, -1],
      [0, 1],
      [-1, 0],
      [1, 0],
    ];
    const targets: BoatTargetState[] = [];
    const seen = new Set<number>();
    const step = Math.max(1, Math.ceil(shores.length / 40));
    const maxRange = 30;
    for (let i = 0; i < shores.length && targets.length < 8; i += step) {
      const shore = shores[i];
      const sx = game.x(shore);
      const sy = game.y(shore);
      for (const [dx, dy] of directions) {
        let crossedWater = false;
        for (let d = 1; d <= maxRange; d++) {
          const x = sx + dx * d;
          const y = sy + dy * d;
          if (!game.isValidCoord(x, y)) break;
          const tile = game.ref(x, y);
          if (game.isWater(tile)) {
            crossedWater = true;
            continue;
          }
          if (!crossedWater) break; // same shoreline, no crossing here
          if (game.isImpassable(tile) || game.hasFallout(tile)) break;
          if (seen.has(tile)) break;
          const owner = game.owner(tile);
          if (owner === player) break;
          if (owner.isPlayer()) {
            const ownerPlayer = owner as Player;
            if (player.isFriendly(ownerPlayer)) break;
            if (!player.canAttackPlayer(ownerPlayer)) break;
          }
          const component = game.getWaterComponent(tile);
          if (component === null || !reachableComponents.has(component)) {
            break;
          }
          const playerOwner = owner.isPlayer() ? (owner as Player) : null;
          seen.add(tile);
          targets.push({
            x,
            y,
            owner: playerOwner
              ? this.labelForPlayerID(playerOwner.id())
              : "neutral",
            troops: playerOwner ? playerOwner.troops() : null,
            tiles: playerOwner ? playerOwner.numTilesOwned() : null,
          });
          break;
        }
      }
    }
    return targets;
  }

  private snapshot(status: string): Snapshot {
    const game = this.requireGame();
    const player = game.player(this.humanID);
    this.refreshTribeIDs(game);
    const spawnTile = player.spawnTile();
    // Where can the human actually build? The LLM knows it wants a port
    // but not which owned tile is coastal, so expose valid coordinates.
    const sampled: TileRef[] = [];
    const shores: TileRef[] = [];
    let seen = 0;
    for (const tile of player.tiles()) {
      seen++;
      if (seen % 25 === 0 && sampled.length < 160) sampled.push(tile);
      if (shores.length < 120 && game.isShore(tile)) shores.push(tile);
      if (sampled.length >= 160 && shores.length >= 120) break;
    }
    const sitesFor = (unit: UnitType, tiles: TileRef[]) => {
      const sites: { x: number; y: number }[] = [];
      for (const tile of tiles) {
        if (sites.length >= 3) break;
        if (player.canBuild(unit, tile) !== false) {
          sites.push({ x: game.x(tile), y: game.y(tile) });
        }
      }
      return sites;
    };
    const buildSites = {
      city: sitesFor(UnitType.City, sampled),
      port: sitesFor(UnitType.Port, shores.length > 0 ? shores : sampled),
      "defense-post": sitesFor(UnitType.DefensePost, sampled),
      "missile-silo": sitesFor(UnitType.MissileSilo, sampled),
    };
    const winner = game.getWinner();    const winnerName =
      winner === null
        ? null
        : typeof winner === "string"
          ? winner
          : typeof (winner as { name?: unknown }).name === "function"
            ? (winner as { name: () => string }).name()
            : null;
    return {
      status,
      gameId: GAME_ID,
      tick: game.ticks(),
      inSpawnPhase: game.inSpawnPhase(),
      width: game.width(),
      height: game.height(),
      winner: winnerName,
      tribes: game
        .players()
        .filter(
          (p) => p.id() !== this.humanID && !this.nationIDs.includes(p.id()),
        ).length,
      tribe_list: this.tribeIDs.map((id, index) => {
        if (!game.hasPlayer(id)) {
          return {
            id: `tribe-${index + 1}`,
            name: "fallen tribe",
            type: "tribe" as const,
            troops: 0,
            tiles: 0,
            alive: false,
            borders_human: false,
            incoming_troops: 0,
          };
        }
        const tribe = game.player(id);
        return {
          id: `tribe-${index + 1}`,
          name: tribe.name(),
          type: "tribe" as const,
          troops: tribe.troops(),
          tiles: tribe.numTilesOwned(),
          alive: tribe.isAlive(),
          borders_human: player.sharesBorderWith(tribe),
          // Retreating attacks are heading home, not pressure: exclude them
          // so dogpile rules read committed force only.
          incoming_troops: tribe
            .incomingAttacks()
            .filter((attack) => !attack.retreating())
            .reduce((sum, attack) => sum + attack.troops(), 0),
        };
      }),
      boats: player.units([UnitType.TransportShip]).map((boat) => ({
        id: String(boat.id()),
        troops: boat.troops(),
      })),
      // Warships have health, not troops: they fight for sea control while
      // transport boats only carry a landing. Kept as their own list so the
      // agent never confuses "build a boat to defend" (warship) with "send a
      // landing" (transport).
      warships: player.units([UnitType.Warship]).map((ship) => ({
        id: String(ship.id()),
        level: ship.level(),
        health: ship.health(),
        max_health: ship.info().maxHealth ?? null,
        x: game.x(ship.tile()),
        y: game.y(ship.tile()),
      })),
      boat_targets: this.boatTargets(game, player),
      // All human units except transport ships (those live under boats, and
      // humans manage them through the boat UI, not the build menu).
      units: player
        .units()
        .filter((u) => u.type() !== UnitType.TransportShip)
        .map((u) => {
          const tile = u.tile();
          return {
            id: String(u.id()),
            type: u.type(),
            level: u.level(),
            x: game.x(tile),
            y: game.y(tile),
            troops: u.troops(),
            under_construction: u.isUnderConstruction(),
          };
        }),
      alliances: player.alliances().map((a) => {
        const other = a.other(player);
        return {
          id: this.labelForPlayerID(other.id()),
          name: other.name(),
          expires_in: a.expiresAt() - game.ticks(),
          extension_requested: a.onlyOneAgreedToExtend(),
        };
      }),
      alliance_requests: {
        incoming: player
          .incomingAllianceRequests()
          .filter((r) => r.status() === "pending")
          .map((r) => this.labelForPlayerID(r.requestor().id())),
        outgoing: player
          .outgoingAllianceRequests()
          .filter((r) => r.status() === "pending")
          .map((r) => this.labelForPlayerID(r.recipient().id())),
      },
      embargoes: player.getEmbargoes().map((e) => {
        const target = e.target;
        return { id: this.labelForPlayerID(target.id()), name: target.name() };
      }),
      attacks: player.outgoingAttacks().map((attack) => {
        const target = attack.target() as unknown as {
          isPlayer?: () => boolean;
          name?: () => string;
        };
        return {
          id: attack.id(),
          attacker: attack.attacker().name(),
          target:
            typeof target.isPlayer === "function" && !target.isPlayer()
              ? "terra-nullius"
              : typeof target.name !== "function"
                ? null
                : target.name(),
          troops: attack.troops(),
          retreating: attack.retreating(),
        };
      }),
      incoming_attacks: player.incomingAttacks().map((attack) => ({
        attacker: attack.attacker().name(),
        troops: attack.troops(),
        retreating: attack.retreating(),
      })),
      nations: this.nationIDs.map((id) => {
        const nation = game.player(id);
        return {
          id: nation.id(),
          name: nation.name(),
          type: "nation",
          troops: nation.troops(),
          gold: nation.gold().toString(),
          tiles: nation.numTilesOwned(),
          alive: nation.isAlive(),
          immune: nation.isImmune(),
          borders_human: player.sharesBorderWith(nation),
          // Retreating attacks are heading home, not pressure.
          incoming_troops: nation
            .incomingAttacks()
            .filter((attack) => !attack.retreating())
            .reduce((sum, attack) => sum + attack.troops(), 0),
          // Diplomacy signal: how the nation feels about us, and how many
          // alliances it has betrayed (a betrayer fights at a debuff).
          relation: Relation[player.relation(nation)],
          betrayals: nation.betrayals(),
        };
      }),
      human: {
        id: player.id(),
        name: player.name(),
        smallID: player.smallID(),
        troops: player.troops(),
        maxTroops: game.config().maxTroops(player),
        alive: player.isAlive(),
        // Is there any adjacent unowned land left? An expand order with no
        // neutral border is silently wasted, which the agent cannot see.
        neutralBorder: Array.from(player.borderTiles()).some((tile) =>
          game
            .neighbors(tile)
            .some(
              (n) => game.isLand(n) && game.owner(n) === game.terraNullius(),
            ),
        ),
        buildSites,
        // Exact next price of every build-menu item (engine cost function),
        // so the agent never biases its economy toward just one structure.
        nextCosts: Object.fromEntries(
          Object.entries(BUILDABLE).map(([label, type]) => [
            label,
            game.unitInfo(type).cost(game, player).toString(),
          ]),
        ),
        gold: player.gold().toString(),
        tiles: player.numTilesOwned(),
        spawnTile:
          spawnTile === undefined
            ? null
            : { x: game.x(spawnTile), y: game.y(spawnTile) },
        hash: player.hash(),
      },
    };
  }
}

interface Request {
  id?: number | string;
  cmd?: string;
  mapDir?: string;
  spawnX?: number | null;
  spawnY?: number | null;
  nations?: number;
  difficulty?: string;
  mapSize?: string;
  tribes?: number;
  gameId?: string | null;
  policyPath?: string | null;
  nationBehaviors?: string[] | null;
  ticks?: number;
  nation?: unknown;
  target?: unknown;
  body?: unknown;
  troops?: unknown;
  attackID?: unknown;
  unitID?: unknown;
  unitIDs?: unknown;
  unit?: unknown;
  rocketDirectionUp?: unknown;
  step?: unknown;
  action?: unknown;
  amount?: unknown;
  x?: unknown;
  y?: unknown;
}

const session = new EngineSession();

function writeResponse(payload: Record<string, unknown>): void {
  process.stdout.write(JSON.stringify(payload) + "\n");
}

async function handle(raw: string): Promise<boolean> {
  let request: Request;
  try {
    request = JSON.parse(raw) as Request;
  } catch {
    writeResponse({ ok: false, error: "invalid JSON request" });
    return true;
  }

  const id = request.id ?? null;
  try {
    switch (request.cmd) {
      case "start": {
        if (typeof request.mapDir !== "string") {
          throw new Error("start requires mapDir");
        }
        const result = await session.start(
          request.mapDir,
          request.spawnX ?? null,
          request.spawnY ?? null,
          request.nations ?? 0,
          request.difficulty ?? "easy",
          request.mapSize ?? "full",
          request.tribes ?? 0,
          request.gameId ?? null,
          request.policyPath ?? null,
          request.nationBehaviors ?? null,
        );
        writeResponse({ id, ok: true, result });
        return true;
      }
      case "query":
        writeResponse({ id, ok: true, result: session.query() });
        return true;
      case "decide":
        writeResponse({ id, ok: true, result: session.decide() });
        return true;
      case "advance":
        writeResponse({
          id,
          ok: true,
          result: session.advance(request.ticks as number),
        });
        return true;
      case "attack":
        writeResponse({
          id,
          ok: true,
          result: session.attack(request.target, request.troops),
        });
        return true;
      case "nation_order":
        writeResponse({
          id,
          ok: true,
          result: session.nationOrder(
            request.nation,
            request.target,
            request.troops,
          ),
        });
        return true;
      case "nation_body":
        writeResponse({
          id,
          ok: true,
          result: session.nationBody(request.nation, request.body),
        });
        return true;
      case "nation_observe":
        writeResponse({
          id,
          ok: true,
          result: session.nationObserve(request.nation),
        });
        return true;
      case "tile_info":
        writeResponse({
          id,
          ok: true,
          result: session.tileInfo(request.x, request.y),
        });
        return true;
      case "cancel_attack":
        writeResponse({
          id,
          ok: true,
          result: session.cancelAttack(request.attackID),
        });
        return true;
      case "boat":
        writeResponse({
          id,
          ok: true,
          result: session.boatAttack(request.x, request.y, request.troops),
        });
        return true;
      case "cancel_boat":
        writeResponse({
          id,
          ok: true,
          result: session.cancelBoat(request.unitID),
        });
        return true;
      case "build":
        writeResponse({
          id,
          ok: true,
          result: session.buildUnit(
            request.unit,
            request.x,
            request.y,
            request.rocketDirectionUp,
            request.amount,
          ),
        });
        return true;
      case "upgrade":
        writeResponse({
          id,
          ok: true,
          result: session.upgradeUnit(request.unitID, request.amount),
        });
        return true;
      case "delete_unit":
        writeResponse({
          id,
          ok: true,
          result: session.deleteUnit(request.unitID),
        });
        return true;
      case "alliance_request":
        writeResponse({
          id,
          ok: true,
          result: session.allianceRequest(request.target),
        });
        return true;
      case "alliance_reject":
        writeResponse({
          id,
          ok: true,
          result: session.allianceReject(request.target),
        });
        return true;
      case "alliance_extend":
        writeResponse({
          id,
          ok: true,
          result: session.allianceExtend(request.target),
        });
        return true;
      case "break_alliance":
        writeResponse({
          id,
          ok: true,
          result: session.breakAlliance(request.target),
        });
        return true;
      case "embargo":
        writeResponse({
          id,
          ok: true,
          result: session.embargo(request.target, request.action),
        });
        return true;
      case "donate_gold":
        writeResponse({
          id,
          ok: true,
          result: session.donateGold(request.target, request.amount),
        });
        return true;
      case "donate_troops":
        writeResponse({
          id,
          ok: true,
          result: session.donateTroops(request.target, request.amount),
        });
        return true;
      case "move_warship":
        writeResponse({
          id,
          ok: true,
          result: session.moveWarship(request.unitIDs, request.x, request.y),
        });
        return true;
      case "grid":
        writeResponse({ id, ok: true, result: session.grid(request.step) });
        return true;
      case "save_record":
        writeResponse({ id, ok: true, result: session.saveRecord() });
        return true;
      case "flush_record":
        writeResponse({ id, ok: true, result: session.flushRecord() });
        return true;
      case "close":
        writeResponse({ id, ok: true, result: { status: "closed" } });
        return false;
      default:
        throw new Error(`unknown command: ${String(request.cmd)}`);
    }
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : String(error);
    process.stderr.write(`engine error: ${message}\n`);
    writeResponse({ id, ok: false, error: message });
    return true;
  }
}

const rl = createInterface({ input: process.stdin });
let chain: Promise<void> = Promise.resolve();
let closing = false;

rl.on("line", (line: string) => {
  if (line.trim() === "") return;
  chain = chain.then(async () => {
    if (closing) return;
    const keepOpen = await handle(line);
    if (!keepOpen) {
      closing = true;
      rl.close();
      process.exit(0);
    }
  });
});

rl.on("close", () => {
  if (!closing) {
    process.exit(0);
  }
});
