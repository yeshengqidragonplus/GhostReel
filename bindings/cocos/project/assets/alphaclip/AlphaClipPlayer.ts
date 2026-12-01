// AlphaClipPlayer: plays a transparent VP9 / WebM clip (AlphaClip) in Cocos Creator 3.8 on native platforms.
//
// The component hands the clip to the native core (AlphaClipNative.ts), keeps the clock, uploads each due frame and
// leaves the picture in `texture`: a RenderTexture of the picture's size holding PREMULTIPLIED RGBA
// (AlphaClipTexture.ts). Whoever draws it must blend with One / OneMinusSrcAlpha; a Sprite put into `targetSprite`
// is set up for that (the picture as its sprite frame, the material of shaders/alphaclip-sprite.effect).
//
//   const player = node.addComponent(AlphaClipPlayer);
//   player.targetSprite = sprite;
//   await player.open(clipAsset, metaAsset);   // or a file path / the bytes, and the sidecar text
//   player.play();
//
// Events on the node: 'alphaclip-ready', 'alphaclip-finished', 'alphaclip-error' (with the message).
// In the editor's preview and in web builds there is no native core: open() fails with a message saying so.
import {
    _decorator, Asset, Component, EffectAsset, JsonAsset, Material, RenderTexture, Sprite, SpriteFrame, UITransform,
    assetManager, error,
} from 'cc';
import { AC_AGAIN, AC_END, AC_OK, AlphaClipInfo, AlphaClipStats, alphaClipNative } from './AlphaClipNative';
import { AlphaClipColorDefaults, AlphaClipTexture } from './AlphaClipTexture';

const { ccclass, property } = _decorator;

/** The asset bundle (the folder `shaders` next to this file) that holds the effects. */
export const ALPHACLIP_SHADER_BUNDLE = 'alphaclip-shaders';
const LOG_PREFIX = 'AlphaClip: ';

interface Shaders {
    yuv: EffectAsset;
    edge: EffectAsset;
    sprite: EffectAsset;
}

let shadersPromise: Promise<Shaders> | null = null;
let livePlayers = 0;

function loadShaders (): Promise<Shaders> {
    if (!shadersPromise) {
        shadersPromise = new Promise<Shaders>((resolve, reject) => {
            assetManager.loadBundle(ALPHACLIP_SHADER_BUNDLE, (err, bundle) => {
                if (err || !bundle) {
                    shadersPromise = null;
                    reject(new Error(`cannot load the asset bundle "${ALPHACLIP_SHADER_BUNDLE}": ${err ? err.message : 'not found'}`));
                    return;
                }
                const names = ['alphaclip-yuv-to-rgba', 'alphaclip-edge', 'alphaclip-sprite'];
                bundle.load(names, EffectAsset, (err2, assets) => {
                    if (err2 || !assets || assets.length !== names.length) {
                        shadersPromise = null;
                        reject(new Error(`cannot load the AlphaClip effects: ${err2 ? err2.message : 'missing'}`));
                        return;
                    }
                    resolve({ yuv: assets[0], edge: assets[1], sprite: assets[2] });
                });
            });
        });
    }
    return shadersPromise;
}

@ccclass('AlphaClipPlayer')
export class AlphaClipPlayer extends Component {
    /** The clip: the .webm file as an asset (any asset whose native file is the .webm). */
    @property(Asset)
    clip: Asset | null = null;

    /** The sidecar clip.acmeta.json as a JSON asset; none = automatic (alpha stream present -> native_alpha). */
    @property(JsonAsset)
    meta: JsonAsset | null = null;

    /** Open `clip` and start playing when the component starts. */
    @property
    playOnLoad = true;

    /** Seamless looping inside the core (the clock keeps running). Takes effect at the next end of the clip. */
    @property
    get loop (): boolean { return this._loop; }
    set loop (v: boolean) {
        this._loop = v;
        const native = alphaClipNative();
        if (native && this._handle) { native.setLoop(this._handle, v); }
    }

    /** A Sprite that shows the picture; it gets the picture as its sprite frame and a premultiplied-alpha material. */
    @property(Sprite)
    targetSprite: Sprite | null = null;

    /** Resize the target sprite's node to the picture's size when a clip is opened. */
    @property
    resizeTarget = true;

    /** Playback rate: 1 = normal; 0 holds the picture. Frames that are not due any more are skipped. */
    @property
    speed = 1;

    /** Used when the sidecar does not name the colour matrix: BT.709 (on) or BT.601 (off). */
    @property
    defaultBt709 = true;

    /** Used when the sidecar does not name the range: full (on) or limited (off). */
    @property
    defaultFullRange = false;

    /** Chroma samples sit at the left of each 2x2 luma block (video default); off = in the middle. */
    @property
    chromaLeft = true;

    @property
    private _loop = false;

    private _handle = 0;
    private _info: AlphaClipInfo | null = null;
    private _texture: AlphaClipTexture | null = null;
    private _y: Uint8Array | null = null;
    private _u: Uint8Array | null = null;
    private _v: Uint8Array | null = null;
    private _a: Uint8Array | null = null;
    private _started = false;     // the decode thread runs
    private _playing = false;
    private _paused = false;
    private _clockUs = 0;         // what ac_acquire_frame is asked with; keeps growing while looping
    private _framePtsUs = -1;
    private _openSerial = 0;
    private _lastError = '';
    private _spriteFrame: SpriteFrame | null = null;
    private _spriteMaterial: Material | null = null;
    private _spriteEffect: EffectAsset | null = null;

    /** Number of players that have a clip open, and open clips in the native core (both 0 when nothing leaked). */
    static get liveCounts (): { players: number, clips: number, textures: number } {
        const native = alphaClipNative();
        return { players: livePlayers, clips: native ? native.liveCount() : 0, textures: AlphaClipTexture.liveCount };
    }

    static get coreVersion (): string {
        const native = alphaClipNative();
        return native ? native.version() : '';
    }

    /** The picture: premultiplied RGBA at the picture's size; null until a clip is open. */
    get texture (): RenderTexture | null { return this._texture ? this._texture.output : null; }
    /** The texture object (passes, counters); tests use it. */
    get clipTexture (): AlphaClipTexture | null { return this._texture; }
    get info (): AlphaClipInfo | null { return this._info; }
    get isOpen (): boolean { return this._handle !== 0; }
    get isPlaying (): boolean { return this._playing; }
    get isPaused (): boolean { return this._paused; }
    get lastError (): string { return this._lastError; }
    /** Length of the clip in seconds (one pass). */
    get duration (): number { return this._info ? this._info.loopPeriodUs / 1e6 : 0; }
    /** Position inside the clip in seconds. */
    get position (): number {
        if (!this._info) { return 0; }
        const period = this._info.loopPeriodUs;
        return (this._loop && period > 0 ? this._clockUs % period : Math.min(this._clockUs, period)) / 1e6;
    }
    /** pts of the frame that is shown, in seconds (inside one pass); -1 before the first frame. */
    get framePts (): number {
        if (this._framePtsUs < 0 || !this._info) { return -1; }
        const period = this._info.loopPeriodUs;
        return (period > 0 ? this._framePtsUs % period : this._framePtsUs) / 1e6;
    }
    get stats (): AlphaClipStats | null {
        const native = alphaClipNative();
        return native && this._handle ? native.stats(this._handle) : null;
    }

    start (): void {
        if (this.clip && !this.isOpen) {
            const play = this.playOnLoad;
            this.open(this.clip, this.meta).then((ok) => {
                if (ok && play) { this.play(); }
            });
        }
    }

    /**
     * Opens a clip (and closes the one that was open). `source`: an asset whose native file is the .webm, a file
     * path the engine can read, or the bytes. `meta`: the sidecar as a JSON asset, as text or as an object; null or
     * nothing = no sidecar. Resolves to false after a failure (see lastError and the 'alphaclip-error' event).
     */
    async open (source: Asset | string | ArrayBuffer | Uint8Array, meta?: JsonAsset | string | object | null): Promise<boolean> {
        this.close();
        const serial = ++this._openSerial;
        const native = alphaClipNative();
        if (!native) {
            return this._fail('the native core is not available here (it exists in native builds only, not in the editor preview or on the web)');
        }
        let shaders: Shaders;
        try {
            shaders = await loadShaders();
        } catch (e) {
            return this._fail((e as Error).message);
        }
        if (serial !== this._openSerial || !this.isValid) { return false; }   // closed or reopened meanwhile

        let metaText: string | null = null;
        if (meta instanceof JsonAsset) {
            metaText = JSON.stringify(meta.json);
        } else if (typeof meta === 'string') {
            metaText = meta;
        } else if (meta) {
            metaText = JSON.stringify(meta);
        }
        const src = source instanceof Asset ? source.nativeUrl : source;
        if (source instanceof Asset && !src) {
            return this._fail('the clip asset has no native file');
        }
        const handle = native.open(src as string | ArrayBuffer | Uint8Array, metaText);
        if (!handle) {
            return this._fail(`cannot open the clip: ${native.lastError()} (status ${native.openStatus()})`);
        }
        const info = native.info(handle);
        if (!info) {
            native.close(handle);
            return this._fail('cannot read the clip information');
        }
        this._handle = handle;
        this._info = info;
        livePlayers++;
        native.setLoop(handle, this._loop);
        const w = info.width; const h = info.height; const cw = (w + 1) >> 1; const ch = (h + 1) >> 1;
        this._y = new Uint8Array(w * h);
        this._u = new Uint8Array(cw * ch);
        this._v = new Uint8Array(cw * ch);
        this._a = info.hasAlphaPlane ? new Uint8Array(w * h) : null;
        const defaults: AlphaClipColorDefaults = { bt709: this.defaultBt709, fullRange: this.defaultFullRange, chromaLeft: this.chromaLeft };
        this._texture = new AlphaClipTexture(info, native.lut(handle), defaults, shaders.yuv, shaders.edge);
        this._started = false;
        this._playing = false;
        this._paused = false;
        this._clockUs = 0;
        this._framePtsUs = -1;
        this._lastError = '';
        this._bindSprite(shaders.sprite);
        this.node.emit('alphaclip-ready', this);
        return true;
    }

    /** Starts or resumes playing; after the end (or stop) it starts again from the beginning. */
    play (): void {
        const native = alphaClipNative();
        if (!native || !this._handle) { return; }
        if (this._paused) {
            this._paused = false;
            return;
        }
        if (this._playing) { return; }
        if (this._started) {
            native.seek(this._handle, 0);
        } else {
            // The decode thread starts with the first play(): a player that only has a clip assigned uses none.
            // (A frame shown with showFrameAt() left the stream somewhere: start from the beginning.)
            native.seek(this._handle, 0);
            const st = native.start(this._handle);
            if (st !== AC_OK) {
                this._fail(`cannot start decoding: ${native.lastError(this._handle)} (status ${st})`);
                return;
            }
            this._started = true;
        }
        this._clockUs = 0;
        this._playing = true;
    }

    pause (): void {
        if (this._playing) { this._paused = true; }
    }

    /** Stops playing; the position goes back to 0, the picture stays. */
    stop (): void {
        this._playing = false;
        this._paused = false;
        this._clockUs = 0;
    }

    /** Jumps to a position in seconds (inside one pass). The picture follows as soon as the frame is decoded. */
    seek (seconds: number): void {
        const native = alphaClipNative();
        if (!native || !this._handle || !this._info) { return; }
        const us = Math.max(0, Math.min(Math.round(seconds * 1e6), Math.max(0, this._info.loopPeriodUs - 1)));
        native.seek(this._handle, us);
        this._clockUs = us;
        if (this._started && !this._playing) {
            this._pump();   // a stopped or finished player shows the frame as soon as it arrives (see update)
        }
    }

    /**
     * Shows exactly the frame that is displayed at `seconds`, decoded on the calling thread. Only for a player whose
     * decode thread has not been started yet (before the first play()): posters, tests. Returns false otherwise or
     * when decoding fails.
     */
    showFrameAt (seconds: number): boolean {
        const native = alphaClipNative();
        if (!native || !this._handle || !this._texture || this._started) { return false; }
        const us = Math.max(0, Math.round(seconds * 1e6));
        let st = native.seek(this._handle, us);
        if (st === AC_OK) {
            st = native.decodeNext(this._handle, this._y!, this._u!, this._v!, this._a);
        }
        if (st !== AC_OK) {
            this._lastError = `cannot decode the frame at ${seconds} s: ${native.lastError(this._handle)} (status ${st})`;
            error(LOG_PREFIX + this._lastError);
            return false;
        }
        this._framePtsUs = native.framePts(this._handle);
        this._clockUs = us;
        this._texture.upload(this._y!, this._u!, this._v!, this._a);
        return true;
    }

    /** Closes the clip and frees everything; the target sprite shows nothing. */
    close (): void {
        this._openSerial++;
        if (this._handle) {
            const native = alphaClipNative();
            if (native) { native.close(this._handle); }
            this._handle = 0;
            livePlayers--;
        }
        if (this.targetSprite && this.targetSprite.isValid && this._spriteFrame && this.targetSprite.spriteFrame === this._spriteFrame) {
            this.targetSprite.spriteFrame = null;
            this.targetSprite.customMaterial = null;
        }
        if (this._spriteFrame) { this._spriteFrame.destroy(); this._spriteFrame = null; }
        if (this._spriteMaterial) { this._spriteMaterial.destroy(); this._spriteMaterial = null; }
        if (this._texture) { this._texture.destroy(); this._texture = null; }
        this._info = null;
        this._y = this._u = this._v = this._a = null;
        this._started = this._playing = this._paused = false;
        this._clockUs = 0;
        this._framePtsUs = -1;
    }

    update (dt: number): void {
        if (!this._handle || !this._started) { return; }
        if (this._playing && !this._paused) {
            this._clockUs += dt * 1e6 * Math.max(0, this.speed);
        }
        this._pump();
    }

    onDestroy (): void {
        this.close();
    }

    // Takes the frame that is due, if any, and notices the end.
    private _pump (): void {
        const native = alphaClipNative();
        if (!native || !this._handle || !this._texture || !this._info) { return; }
        const st = native.acquire(this._handle, Math.floor(this._clockUs), this._y!, this._u!, this._v!, this._a);
        if (st === AC_OK) {
            this._framePtsUs = native.framePts(this._handle);
            this._texture.upload(this._y!, this._u!, this._v!, this._a);
        } else if (st !== AC_AGAIN && st !== AC_END) {
            this._playing = false;
            this._fail(`decoding failed: ${native.lastError(this._handle)} (status ${st})`);
            return;
        }
        // The last frame stays for its own duration; then the clip is over (never while looping).
        if (this._playing && !this._loop && this._clockUs >= this._info.loopPeriodUs) {
            this._playing = false;
            this._paused = false;
            this._clockUs = 0;
            this.node.emit('alphaclip-finished', this);
        }
    }

    /** Call after changing `targetSprite` while a clip is open: the new sprite gets the picture. */
    rebindSprite (): void {
        if (this._spriteEffect) { this._bindSprite(this._spriteEffect); }
    }

    private _bindSprite (effect: EffectAsset): void {
        this._spriteEffect = effect;
        const sprite = this.targetSprite;
        if (!sprite || !this._texture || !this._info) { return; }
        if (this._spriteFrame) { this._spriteFrame.destroy(); }
        if (this._spriteMaterial) { this._spriteMaterial.destroy(); }
        const frame = new SpriteFrame();
        frame.texture = this._texture.output;
        const material = new Material();
        material.initialize({ effectAsset: effect });
        this._spriteFrame = frame;
        this._spriteMaterial = material;
        sprite.sizeMode = Sprite.SizeMode.CUSTOM;
        sprite.customMaterial = material;
        sprite.spriteFrame = frame;
        if (this.resizeTarget) {
            const ui = sprite.getComponent(UITransform);
            if (ui) { ui.setContentSize(this._info.contentW, this._info.contentH); }
        }
    }

    private _fail (message: string): boolean {
        this._lastError = message;
        error(LOG_PREFIX + message);
        if (this.isValid && this.node) { this.node.emit('alphaclip-error', message, this); }
        return false;
    }
}
