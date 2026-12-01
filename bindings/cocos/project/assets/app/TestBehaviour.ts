// Behaviour of AlphaClipPlayer in the running game (part D of core/tests/test_cocos.py): play, pause, seek, the end
// of the clip, looping, stopping, errors, and that nothing is left behind. Each entry of the returned list is
// {name, ok, detail}. The picture checks are in TestRunner.ts.
//
// cfg (the same as the Godot test's): {clip, clip_frames, clip_seconds, keyed_clip, keyed_edge_meta, missing,
// truncated, garbage, cycles, soak_seconds}
import { Color, Node, RenderTexture, director } from 'cc';
import { AC_ALPHA_KEYED, AC_ALPHA_NATIVE } from '../alphaclip/AlphaClipNative';
import { AlphaClipPlayer } from '../alphaclip/AlphaClipPlayer';
import { framesDrawn, makeOffscreenStage } from './Stage';

export interface BehaviourResult { name: string; ok: boolean; detail: string; info?: boolean; }

function now (): number { return performance.now() / 1000; }

/** Waits `seconds` of wall time, letting the game run its frames. */
async function wait (seconds: number): Promise<void> {
    const end = now() + seconds;
    while (now() < end) { await framesDrawn(1); }
}

/** Smallest and largest alpha of a picture. */
function alphaRange (rt: RenderTexture | null): string {
    if (!rt) { return 'none'; }
    const px = rt.readPixels();
    if (!px) { return 'none'; }
    let lo = 255; let hi = 0;
    for (let i = 3; i < px.length; i += 4) {
        if (px[i] < lo) { lo = px[i]; }
        if (px[i] > hi) { hi = px[i]; }
    }
    return `${lo}..${hi}`;
}

function counts (): string {
    const c = AlphaClipPlayer.liveCounts;
    return `${c.players}/${c.clips}/${c.textures}`;
}

function textureMemory (): number {
    return director.root!.device.memoryStatus.textureSize;
}

export async function runBehaviour (host: Node, cfg: Record<string, any>): Promise<BehaviourResult[]> {
    const results: BehaviourResult[] = [];
    const check = (ok: boolean, name: string, detail: unknown = ''): void => {
        results.push({ name, ok: !!ok, detail: typeof detail === 'string' ? detail : JSON.stringify(detail) });
    };
    const note = (text: string): void => { results.push({ name: text, ok: true, detail: '', info: true }); };
    const make = (name: string): AlphaClipPlayer => {
        const node = new Node(name);
        host.addChild(node);
        const p = node.addComponent(AlphaClipPlayer);
        p.playOnLoad = false;
        return p;
    };
    const free = (p: AlphaClipPlayer): void => { p.node.destroy(); };

    const clip: string = cfg.clip;
    const seconds: number = cfg.clip_seconds;
    const frame = seconds / cfg.clip_frames;
    await framesDrawn(3);
    const base = counts();

    // ---- a player that has a clip but was never played
    const p = make('behaviour');
    const opened = await p.open(clip);
    check(opened && p.isOpen && p.texture !== null, 'open() gives the player a picture texture', p.lastError);
    if (!opened) { free(p); return results; }
    const info = p.info!;
    const tex = p.clipTexture!;
    check(p.texture!.width === info.contentW && p.texture!.height === info.contentH && info.alphaMode === AC_ALPHA_NATIVE && info.hasAlphaPlane === 1,
        'the texture has the picture\'s size; without a sidecar a clip with an alpha stream is native_alpha', [p.texture!.width, p.texture!.height, info.alphaMode]);
    check(Math.abs(p.duration - seconds) < 0.05, 'the player reports the clip\'s length', p.duration);
    await framesDrawn(3);
    check(!p.isPlaying && tex.framesShown === 0 && alphaRange(p.texture) === '0..0',
        'before the first play nothing is decoded and the picture is fully transparent', [tex.framesShown, alphaRange(p.texture)]);
    const one = AlphaClipPlayer.liveCounts;
    check(counts() !== base && one.players === 1 && one.clips === 1 && one.textures === 1, 'one player holds one core clip and one texture', one);

    // ---- playing
    let finished = 0;
    p.node.on('alphaclip-finished', () => { finished++; });
    p.play();
    await wait(0.5);
    let shown = tex.framesShown;
    let pos = p.position;
    check(p.isPlaying && pos > 0.35 && pos < 0.8, 'after half a second of playing the position is about half a second', pos);
    check(shown >= Math.floor(pos / frame) - 3 && shown <= Math.floor(pos / frame) + 2, 'about one frame per frame time was shown', [shown, pos / frame]);
    check(p.framePts <= pos + 1e-6 && p.framePts > pos - 3 * frame, 'the frame on screen is the one for the current position', [p.framePts, pos]);
    check(alphaRange(p.texture) === '0..255', 'the picture has transparent and opaque pixels', alphaRange(p.texture));

    // ---- pause and resume
    p.pause();
    await framesDrawn(3);
    shown = tex.framesShown;
    pos = p.position;
    await wait(0.3);
    check(tex.framesShown === shown && p.position === pos && p.isPlaying && p.isPaused, 'paused: no new frame, the position stands still', [tex.framesShown - shown, p.position - pos]);
    p.play();
    await wait(0.3);
    check(tex.framesShown > shown + 4 && p.position > pos + 0.2, 'resumed: frames and position move again', [tex.framesShown - shown, p.position - pos]);

    // ---- pausing the game's logic (director.pause) pauses the player
    director.pause();
    await framesDrawn(3);
    shown = tex.framesShown;
    await wait(0.25);
    const stood = tex.framesShown === shown;
    director.resume();
    await wait(0.2);
    check(stood && tex.framesShown > shown, 'director.pause() stops the frames, director.resume() brings them back', [stood, tex.framesShown - shown]);

    // ---- seek while playing
    const target = seconds * 0.75;
    p.seek(target);
    await wait(0.2);
    check(p.framePts >= target - frame && p.framePts < target + 0.4, 'after a seek the frames come from the new position', [p.framePts, target]);

    // ---- the end of the clip
    finished = 0;
    await wait(seconds * 0.25 + 0.5);
    check(finished === 1 && !p.isPlaying, 'at the end the player emits alphaclip-finished once and stops', [finished, p.isPlaying]);
    check(p.framePts > seconds - 1.5 * frame, 'the last frame of the clip was shown', [p.framePts, seconds]);
    check(p.position === 0, 'after the end the position is back at 0', p.position);
    check(alphaRange(p.texture) === '0..255', 'the last picture stays in the texture', alphaRange(p.texture));
    shown = tex.framesShown;
    p.play();
    await wait(0.25);
    check(p.isPlaying && tex.framesShown > shown && p.framePts < 0.5, 'playing again starts at the first frames', [tex.framesShown - shown, p.framePts]);

    // ---- stop
    p.stop();
    check(!p.isPlaying && p.position === 0, 'stop: not playing, position 0');
    await framesDrawn(2);
    shown = tex.framesShown;
    await wait(0.2);
    check(tex.framesShown === shown, 'stopped: no new frame', tex.framesShown - shown);
    p.play();
    await wait(0.2);
    check(tex.framesShown > shown && p.framePts < 0.45, 'play after stop starts at the beginning', p.framePts);

    // ---- seek while paused: the picture follows
    p.pause();
    await framesDrawn(2);
    p.seek(seconds * 0.5);
    await wait(0.3);
    check(p.isPaused && Math.abs(p.framePts - seconds * 0.5) <= frame, 'a seek while paused shows the frame of the new position', [p.framePts, seconds * 0.5]);
    p.stop();

    // ---- loop: seamless, inside the core
    const p2 = make('looped');
    await p2.open(clip);
    p2.loop = true;
    p2.speed = 4;
    let finished2 = 0;
    p2.node.on('alphaclip-finished', () => { finished2++; });
    p2.play();
    await wait(seconds * 2.6 / 4);
    const frames2 = p2.clipTexture!.framesShown;
    check(p2.isPlaying && finished2 === 0 && frames2 > cfg.clip_frames * 0.6, 'loop: the clip never ends (4x speed, 2.6 passes)', [p2.isPlaying, finished2, frames2]);
    check(p2.position >= 0 && p2.position < seconds + frame, 'loop: the position stays inside one pass', p2.position);
    p2.loop = false;
    await wait(seconds / 4 + 0.4);
    check(!p2.isPlaying && finished2 === 1, 'switching loop off lets the clip end at its next end', [p2.isPlaying, finished2]);
    free(p2);

    // ---- two players, one clip file
    const p3 = make('second');
    await p3.open(clip);
    p.play();
    p3.play();
    p3.seek(seconds * 0.5);
    await wait(0.3);
    check(p3.texture !== p.texture && tex.framesShown > 3 && p3.clipTexture!.framesShown > 3 && p3.framePts > p.framePts + seconds * 0.3,
        'two players of the same clip play independently', [p.framePts, p3.framePts]);
    free(p3);
    await framesDrawn(2);

    // ---- reopening closes the old clip
    const before = counts();
    await p.open(clip);
    await framesDrawn(2);
    check(counts() === before && !p.isPlaying && p.clipTexture !== tex && p.clipTexture!.framesShown === 0,
        'opening again replaces the clip: same counts, a new texture, not playing', [before, counts()]);
    free(p);
    await framesDrawn(3);
    check(counts() === base, 'destroying the players closes their clips and frees their textures', counts());

    // ---- a keyed clip with an edge pass
    const p4 = make('keyed');
    const okKeyed = await p4.open(cfg.keyed_clip, cfg.keyed_edge_meta as string);
    check(okKeyed && p4.info!.alphaMode === AC_ALPHA_KEYED && p4.clipTexture!.hasEdgePass, 'a keyed clip whose sidecar asks for the edge pass gets both', p4.lastError);
    if (okKeyed) {
        p4.play();
        await wait(0.4);
        check(p4.clipTexture!.framesShown > 5 && alphaRange(p4.texture) === '0..255' && p4.clipTexture!.firstPass !== null,
            'it plays, and the keyed picture has transparent and opaque pixels', [p4.clipTexture!.framesShown, alphaRange(p4.texture)]);
    }
    free(p4);

    // ---- showFrameAt: exact frames without a decode thread
    const p5 = make('poster');
    await p5.open(clip);
    const okPoster = p5.showFrameAt(seconds * 0.5);
    await framesDrawn(2);
    check(okPoster && Math.abs(p5.framePts - seconds * 0.5) < frame && !p5.isPlaying && alphaRange(p5.texture) === '0..255',
        'showFrameAt() shows the frame of that time without playing', [p5.framePts, alphaRange(p5.texture)]);
    p5.play();
    await wait(0.2);
    check(p5.isPlaying && p5.framePts < 0.45 && !p5.showFrameAt(0.1), 'play() afterwards starts at the beginning; showFrameAt() is then refused', p5.framePts);
    free(p5);

    // ---- things that must fail cleanly
    const bad: [string, string, string | null][] = [
        ['a file that does not exist', cfg.missing, null],
        ['a file that is not WebM', cfg.garbage, null],
        ['a sidecar that is not JSON', clip, '{'],
        ['a sidecar of an unknown schema', clip, '{"schema": 2, "alpha_mode": "opaque"}'],
        ['a sidecar that contradicts the file (packed_right on a clip with an alpha stream)', clip, '{"schema": 1, "alpha_mode": "packed_right", "content_size": [160, 180]}'],
    ];
    for (const [label, path, meta] of bad) {
        const q = make('bad');
        let errors = 0;
        q.node.on('alphaclip-error', () => { errors++; });
        const ok = await q.open(path, meta);
        q.play();
        await framesDrawn(2);
        check(!ok && !q.isOpen && q.texture === null && !q.isPlaying && q.lastError !== '' && errors === 1, `${label}: nothing plays, an error text, no crash`, q.lastError);
        free(q);
    }
    // A clip cut off in the middle: either it is refused, or it plays what is there and stops.
    const pc = make('cut');
    if (await pc.open(cfg.truncated)) {
        pc.speed = 4;
        pc.play();
        await wait(seconds / 4 + 0.6);
        check(!pc.isPlaying, `a clip cut off in the middle: plays what is there (${pc.clipTexture!.framesShown} frames) and stops`, pc.lastError);
    } else {
        check(pc.lastError !== '', 'a clip cut off in the middle is refused with an error text', pc.lastError);
    }
    free(pc);
    const pe = make('empty');
    pe.play();
    await framesDrawn(2);
    check(!pe.isOpen && !pe.isPlaying && pe.lastError === '', 'a player without a clip: plays nothing, and that is not an error');
    free(pe);
    await framesDrawn(3);
    check(counts() === base, 'the failed opens left nothing behind', counts());

    // ---- create and destroy, many times
    // cfg.cycle_mode: 'mixed' (default: every fourth player lives for one drawn frame, the others are destroyed at
    // once), 'all' (every player is drawn once), 'none'. cfg.cycle_control: instead of players, only what the engine
    // itself needs to draw into a render texture once (a camera and a RenderTexture, no AlphaClip): the yardstick
    // for the process-memory measurement of core/tests/test_cocos.py --memory-cycles.
    const cycles: number = cfg.cycles || 300;
    const mode = (cfg.cycle_mode as string) || 'mixed';
    // cfg.cycle_control can also name what is isolated (for the question of what a reuse of render textures would save):
    //   true / 'stage'  a camera and a NEW render texture each cycle (the default control)
    //   'rt_only'       only a new render texture, created and destroyed, no camera, nothing drawn
    //   'shared_rt'     a new camera each cycle, but always the SAME render texture (created once)
    await framesDrawn(5);
    const mem0 = textureMemory();
    const control = cfg.cycle_control === true ? 'stage' : String(cfg.cycle_control || '');
    const sharedRt = control === 'shared_rt' ? new RenderTexture() : null;
    if (sharedRt) { sharedRt.reset({ width: 320, height: 180 }); }
    for (let i = 0; i < cycles; i++) {
        if (control === 'rt_only') {
            const rt = new RenderTexture();
            rt.reset({ width: 320, height: 180 });
            await framesDrawn(1);
            rt.destroy();
            await framesDrawn(1);
            continue;
        }
        if (control === 'shared_rt') {
            const st = makeOffscreenStage(host, 320, 180, new Color(0, 0, 0, 0), sharedRt!);
            await framesDrawn(1);
            st.root.destroy();
            await framesDrawn(1);
            continue;
        }
        if (control) {
            const st = makeOffscreenStage(host, 320, 180, new Color(0, 0, 0, 0));
            await framesDrawn(1);
            st.root.destroy();
            await framesDrawn(1);
            st.target.destroy();
            continue;
        }
        const q = make('cycle');
        if (i % 5 === 4 && !cfg.cycle_plain) { await q.open(cfg.keyed_clip, cfg.keyed_edge_meta as string); } else { await q.open(clip); }
        q.play();
        // some are destroyed while their decode thread is busy and before anything was drawn, some a frame later
        if (mode === 'all' || (mode === 'mixed' && i % 4 === 0)) { await framesDrawn(1); }
        free(q);
    }
    if (sharedRt) { sharedRt.destroy(); }
    await framesDrawn(6);
    check(counts() === base, `${cycles} players created, played and destroyed: every player, core clip and texture object is gone`, counts());
    // Not a check: the engine's own counter of texture memory does not come back to its start after render textures
    // were drawn into and destroyed, with or without AlphaClip (see docs/m9-notes.md), so it cannot judge a leak.
    note(`the engine's texture-memory counter after the cycles: ${mem0} -> ${textureMemory()} bytes (${textureMemory() - mem0 >= 0 ? '+' : ''}${textureMemory() - mem0})`);

    // ---- a long loop: frames keep coming at the right rate and nothing grows
    const soak: number = cfg.soak_seconds || 0;
    if (soak > 0) {
        const speed = 4;
        const pl = make('soak');
        await pl.open(clip);
        pl.loop = true;
        pl.speed = speed;
        pl.play();
        await wait(1);
        const texMem0 = textureMemory();
        const shown0 = pl.clipTexture!.framesShown;
        const stats0 = pl.stats!;
        const t0 = now();
        await wait(soak);
        const elapsed = now() - t0;
        const frames = pl.clipTexture!.framesShown - shown0;
        const stats1 = pl.stats!;
        const produced = stats1.framesDecoded - stats0.framesDecoded;
        const expected = elapsed * speed / frame;
        check(pl.isPlaying && Math.abs(produced - expected) < 0.5 * speed / frame,
            `looping for ${soak.toFixed(0)} s at ${speed}x: the core decodes at the clock's rate (${produced} frames, ${expected.toFixed(0)} expected)`, [produced, expected]);
        check(frames > 0 && stats1.framesAcquired - stats0.framesAcquired === frames,
            `looping: ${frames} frames were shown, each uploaded once (${stats1.framesDropped - stats0.framesDropped} skipped: the display shows fewer frames than 4x speed delivers)`, [frames, produced]);
        // Changed after the first run on the Pixel 6a (docs/m9-conclusion.md): the check used to demand that the counter
        // does not move at all. On Windows it never did; on the phone it FELL by 4,608,000 bytes (20 textures of 320 x 180 x 4)
        // during the loop: the engine frees textures that were destroyed earlier, late. A fall is not a leak, growth would be.
        check(textureMemory() <= texMem0, 'looping: the engine\'s texture-memory counter does not grow while one clip loops', textureMemory() - texMem0);
        free(pl);
        await framesDrawn(3);
        check(counts() === base, 'after the loop everything is released', counts());
    }
    return results;
}
