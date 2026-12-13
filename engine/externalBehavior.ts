import { AttackExecution } from "../vendor/OpenFrontIO/src/core/execution/AttackExecution";
import { SpawnExecution } from "../vendor/OpenFrontIO/src/core/execution/SpawnExecution";
import {
  Execution,
  Game,
  Nation,
  Player,
} from "../vendor/OpenFrontIO/src/core/game/Game";
import { GameID } from "../vendor/OpenFrontIO/src/core/Schemas";

// Externally-driven nation for the RL sandbox: an expansion autopilot (one
// cadence/gate/ratio body, default the proven Improved-Hard rhythm: 52-tick
// cadence, 38% gate, 15% tranches at TerraNullius) runs every decision, and
// harness-injected orders are drained from the queue ahead of it. Live the
// worker fills the queue between ticks via the nation_order and nation_body
// commands; replays preload it from the taped externalOrders (same code
// path, same ticks — insertion order is identical by construction, so tapes
// replay bit-for-bit). Body switches ride the same tape as reserved
// 0-troop orders (see BODY_SWITCH_ORDERS), so the replayed execution
// reproduces each switch through the identical drain rule.
// Behavior tag shared with the client replay loader: archived replays whose
// record info carries externalOrders attach ExternalExecution instead of
// the production NationExecution (see Executor.nationExecutions).
export const EXTERNAL_BEHAVIOR = "external";

// Autopilot bodies. "ih" is the Improved-Hard rhythm; "p1max" is the
// committed phase-1 race optimum (analysis/maxed_agents.md): the tuned
// opening (20% gate, 15% tranches, 21-tick cadence) through tick 260, then
// the one-tick race (36% gate, 0.5% tranches every tick).
export const EXTERNAL_BODY_IH = "ih";
export const EXTERNAL_BODY_P1MAX = "p1max";

interface BodySegment {
  // Absolute game tick (inclusive) this segment's cadence applies to.
  until: number;
  threshold: number; // fraction of maxTroops the next send requires
  ratio: number; // fraction of current troops sent per decision
  interval: number; // game ticks between decisions
}

const P1MAX_SEGMENTS: BodySegment[] = [
  { until: 260, threshold: 0.2, ratio: 0.15, interval: 21 },
  {
    until: Number.MAX_SAFE_INTEGER,
    threshold: 0.36,
    ratio: 0.005,
    interval: 1,
  },
];

// Body-switch orders: reserved 0-troop orders whose targetID is one of
// these 8-character alphanumeric sentinels (fits the production ID schema,
// so they tape through the externalOrders zod contract unmodified). Player
// ids come from nextID() (8-char base36), so honor a sentinel only when no
// live player owns its id — otherwise it would be a (astronomically
// unlikely) colliding real attack.
const BODY_SWITCH_ORDERS: Readonly<Record<string, string>> = {
  SWITCHIH: EXTERNAL_BODY_IH,
  SWITCHP1: EXTERNAL_BODY_P1MAX,
};

// Worker-side mapping from body name to the sentinel targetID it tapes as.
export const BODY_ORDER_TARGETS: Readonly<Record<string, string>> = {
  [EXTERNAL_BODY_IH]: "SWITCHIH",
  [EXTERNAL_BODY_P1MAX]: "SWITCHP1",
};

const DECISION_INTERVAL = 52;
const THRESHOLD = 0.38;
const RATIO = 0.15;

export interface ExternalOrder {
  // Game tick at which the harness injected the order. Drained by the first
  // tick() with a later tick number — live and replay agree because both go
  // through this same drain rule.
  tick: number;
  // Spawn-order nation index (parallel to nationBehaviors); the replay
  // loader preloads each playback execution with its own slice.
  nation: number;
  // Resolved player id (live) / taped player id (replay). Player ids are
  // stable across identical boots (humans first, then nations, one RNG).
  targetID: string;
  troops: number;
}

export class ExternalExecution implements Execution {
  private active = true;
  private mg!: Game;
  private player: Player | null = null;
  private spawnExecAdded = false;
  private lastDecisionTick = -1;
  private body: string = EXTERNAL_BODY_IH;
  private queue: ExternalOrder[];

  constructor(
    private gameID: GameID,
    private nation: Nation,
    orders?: ExternalOrder[],
  ) {
    this.queue = orders ? [...orders] : [];
  }

  isActive(): boolean {
    return this.active;
  }

  activeDuringSpawnPhase(): boolean {
    return true;
  }

  init(mg: Game, _ticks: number) {
    this.mg = mg;
    if (!this.mg.hasPlayer(this.nation.playerInfo.id)) {
      this.player = this.mg.addPlayer(this.nation.playerInfo);
    } else {
      this.player = this.mg.player(this.nation.playerInfo.id);
    }
  }

  /** Live path: the worker pushes harness orders here between ticks. */
  enqueue(order: ExternalOrder): void {
    this.queue.push(order);
  }

  tick(ticks: number) {
    const player = this.player;
    if (player === null) {
      return;
    }
    // Spawn path mirrors ImprovedHardExecution (production HumansVsNations
    // random placement), so external tapes share the same worlds as IH.
    if (this.mg.inSpawnPhase()) {
      if (player.hasSpawned() || this.spawnExecAdded) {
        return;
      }
      this.mg.addExecution(
        new SpawnExecution(this.gameID, this.nation.playerInfo),
      );
      this.spawnExecAdded = true;
      return;
    }
    if (!player.hasSpawned()) {
      return;
    }
    if (!player.isAlive()) {
      this.active = false;
      return;
    }
    // Injected orders drain before the autopilot, in queue order. Body
    // switches are honored from reserved sentinels unless a real player
    // id collides; unknown targets (corrupt tape) are skipped — failing
    // loudly would break the replay mid-tick, and the skip is
    // deterministic on both sides.
    while (this.queue.length > 0 && this.queue[0].tick < ticks) {
      const order = this.queue.shift()!;
      const switchBody = BODY_SWITCH_ORDERS[order.targetID];
      if (switchBody !== undefined && !this.mg.hasPlayer(order.targetID)) {
        this.body = switchBody;
        this.lastDecisionTick = -1; // restart the body's cadence
        continue;
      }
      if (!this.mg.hasPlayer(order.targetID)) {
        continue;
      }
      this.mg.addExecution(
        new AttackExecution(order.troops, player, order.targetID),
      );
    }
    // Autopilot decision: the active body's cadence, gate and ratio.
    // Grid: the first decision fires on the first post-spawn tick (the
    // original behavior — committed farm tapes depend on it), and the
    // next when a full interval has elapsed since the last decision.
    const segment =
      this.body === EXTERNAL_BODY_P1MAX
        ? P1MAX_SEGMENTS.find((seg) => ticks <= seg.until) ?? P1MAX_SEGMENTS[
            P1MAX_SEGMENTS.length - 1
          ]
        : undefined;
    const interval = segment === undefined ? DECISION_INTERVAL : segment.interval;
    const threshold = segment === undefined ? THRESHOLD : segment.threshold;
    const ratio = segment === undefined ? RATIO : segment.ratio;
    if (this.lastDecisionTick >= 0 && ticks - this.lastDecisionTick < interval) {
      return;
    }
    this.lastDecisionTick = ticks;
    const cap = this.mg.config().maxTroops(player);
    const troops = player.troops();
    if (troops < threshold * cap) {
      return;
    }
    this.mg.addExecution(
      new AttackExecution(
        troops * ratio,
        player,
        this.mg.terraNullius().id(),
      ),
    );
  }
}
