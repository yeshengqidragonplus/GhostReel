// Test runner of the AlphaClip Cocos binding. core/tests/test_cocos.py starts the game with a job file and judges
// what this writes. It needs the real game (a native build) and the real renderer.
//
// jobs.json: {"out": <folder>, "pictures": [job...], "behaviour": {...} | null}
// A picture job is what core/tests/test_preview.py gives the preview page and test_godot.py gives Godot:
//   {name, clip (path the engine can read), meta (sidecar text or null), at_us, default_matrix, default_full_range,
//    chroma_shift, want_output, want_pre, scene: null | {bg: [r,g,b], blend: "premultiplied"|"straight", zoom, filter}}
// For each job the clip is opened by an AlphaClipPlayer, the frame of time at_us is shown, and what the graphics card
// holds is read back and written as raw RGBA, in the row order the engine's readPixels gives (report.json says
// which: "rows_bottom_first"):
//   <out>/<name>.output.rgba   the picture (premultiplied RGBA)
//   <out>/<name>.pre.rgba      the first pass, when an edge pass follows it
//   <out>/<name>.scene.rgba    a Sprite showing the picture over a plain background, magnified `zoom` times
// <out>/report.json says what happened; it is written last, so its presence means the run finished.
import { Color, Material, Node, RenderTexture, Sprite, SpriteFrame, Texture2D, UITransform, error, game, log, native } from 'cc';
import { AlphaClipPlayer } from '../alphaclip/AlphaClipPlayer';
import { OFFSCREEN_LAYER, deviceFacts, framesDrawn, makeOffscreenStage, writeBytes } from './Stage';
import { runBehaviour } from './TestBehaviour';

interface SceneJob { bg: number[]; blend?: string; zoom?: number; filter?: string; }
interface PictureJob {
    name: string; clip: string; meta: string | null; at_us: number;
    default_matrix?: string; default_full_range?: boolean; chroma_shift?: number;
    want_output?: boolean; want_pre?: boolean; scene?: SceneJob | null;
}
interface Jobs { out: string; pictures?: PictureJob[]; behaviour?: Record<string, unknown> | null; }

const pinned = new Set<Material>();

export async function runTests (host: Node, jobsPath: string): Promise<void> {
    const report: Record<string, any> = { errors: [], pictures: {}, behaviour: [], finished: false };
    let out = '';
    try {
        const jobs = JSON.parse(native.fileUtils.getStringFromFile(jobsPath)) as Jobs;
        out = jobs.out.replace(/\\/g, '/').replace(/\/$/, '');
        native.fileUtils.createDirectory(out);
        report.device = deviceFacts();
        report.core = AlphaClipPlayer.coreVersion;
        report.counts_start = AlphaClipPlayer.liveCounts;
        // What readPixels returns first: the bottom row on the backends whose framebuffers start at the bottom.
        report.rows_bottom_first = (report.device.screen_space_sign_y as number) > 0;
        await framesDrawn(2);
        for (const job of jobs.pictures || []) {
            try {
                await picture(host, job, out, report);
            } catch (e) {
                report.errors.push(`${job.name}: ${(e as Error).message}`);
                error(`AlphaClip test runner: ${job.name}: ${(e as Error).message}`);
            }
        }
        if (jobs.behaviour) {
            report.behaviour = await runBehaviour(host, jobs.behaviour);
        }
        await framesDrawn(3);
        report.counts_end = AlphaClipPlayer.liveCounts;
        report.finished = true;
    } catch (e) {
        report.errors.push(`runner: ${(e as Error).message}`);
        error(`AlphaClip test runner: ${(e as Error).message}`);
    }
    if (out) {
        native.fileUtils.writeStringToFile(JSON.stringify(report, null, 1), `${out}/report.json`);
    }
    log(`AlphaClip test runner: finished, ${report.errors.length} error(s)`);
    game.end();
}

function save (rt: RenderTexture, path: string): number[] {
    const pixels = rt.readPixels();
    if (!pixels || !writeBytes(path, pixels)) {
        throw new Error(`cannot write ${path}`);
    }
    return [rt.width, rt.height];
}

async function picture (host: Node, job: PictureJob, out: string, report: Record<string, any>): Promise<void> {
    const node = new Node(`job-${job.name}`);
    host.addChild(node);
    const player = node.addComponent(AlphaClipPlayer);
    player.playOnLoad = false;
    player.defaultBt709 = (job.default_matrix || 'bt709') !== 'bt601';
    player.defaultFullRange = !!job.default_full_range;
    player.chromaLeft = (job.chroma_shift === undefined ? 0.25 : job.chroma_shift) !== 0;
    let stage: ReturnType<typeof makeOffscreenStage> | null = null;
    let plainFrame: SpriteFrame | null = null;
    try {
        if (!await player.open(job.clip, job.meta)) {
            throw new Error(`open failed: ${player.lastError}`);
        }
        const info = player.info!;
        const tex = player.clipTexture!;
        const scene = job.scene || null;
        if (scene) {
            const zoom = scene.zoom || 1;
            const w = info.contentW * zoom; const h = info.contentH * zoom;
            stage = makeOffscreenStage(host, w, h, new Color(scene.bg[0], scene.bg[1], scene.bg[2], 255));
            const spriteNode = new Node('picture');
            spriteNode.layer = OFFSCREEN_LAYER;
            stage.root.addChild(spriteNode);
            spriteNode.addComponent(UITransform).setContentSize(w, h);
            const sprite = spriteNode.addComponent(Sprite);
            sprite.sizeMode = Sprite.SizeMode.CUSTOM;
            const filter = scene.filter === 'nearest' ? Texture2D.Filter.NEAREST : Texture2D.Filter.LINEAR;
            tex.output.setFilters(filter, filter);
            if ((scene.blend || 'premultiplied') === 'premultiplied') {
                // What a user does: hand the sprite to the player (it gets the picture and the premultiplied material).
                player.targetSprite = sprite;
                player.resizeTarget = false;
                player.rebindSprite();
            } else {
                // The control: the picture as an ordinary sprite texture, drawn with the engine's default (straight) blend.
                plainFrame = new SpriteFrame();
                plainFrame.texture = tex.output;
                sprite.spriteFrame = plainFrame;
                // The engine makes its material for render-texture sprites once and keeps it in a table without
                // holding a reference: when the last sprite that uses it goes away the asset system destroys it,
                // and the next sprite gets a dead material. Hold one reference for the whole run.
                const builtin = sprite.getSharedMaterial(0);
                if (builtin && !pinned.has(builtin)) {
                    builtin.addRef();
                    pinned.add(builtin);
                }
            }
        }
        if (!player.showFrameAt(job.at_us / 1e6)) {
            throw new Error(`no frame: ${player.lastError}`);
        }
        // The upload happened now; the passes run with the next draw, the stage's camera right after them.
        let guard = 0;
        do { await framesDrawn(1); } while (tex.pending && ++guard < 10);
        await framesDrawn(1);
        const entry: Record<string, any> = {
            pts_us: Math.round(player.framePts * 1e6), frames_shown: tex.framesShown, edge_pass: tex.hasEdgePass,
            width: info.contentW, height: info.contentH,
        };
        if (job.want_output !== false) {
            save(tex.output, `${out}/${job.name}.output.rgba`);
        }
        if (job.want_pre && tex.firstPass) {
            save(tex.firstPass, `${out}/${job.name}.pre.rgba`);
        }
        if (stage) {
            const size = save(stage.target, `${out}/${job.name}.scene.rgba`);
            entry.scene_width = size[0];
            entry.scene_height = size[1];
        }
        report.pictures[job.name] = entry;
    } finally {
        // Order matters in a native build: a node's destroy() takes effect at the end of the frame, and a camera
        // that is destroyed then still points at its render target. So the nodes go first, and the stage's target
        // only after the frame in which they really went.
        if (stage) { stage.root.destroy(); }
        node.destroy();
        await framesDrawn(1);
        if (plainFrame) { plainFrame.destroy(); }
        if (stage) { stage.target.destroy(); }
    }
}
