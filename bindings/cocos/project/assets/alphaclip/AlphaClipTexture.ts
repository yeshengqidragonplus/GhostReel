// The graphics side of one AlphaClip clip in Cocos Creator: the plane textures, the one or two passes that turn them
// into the picture, and the picture itself, a RenderTexture holding PREMULTIPLIED RGBA at the picture's size.
//
//   Y/U/V[/A] planes ──[alphaclip-yuv-to-rgba]──▶ output                              no edge pass
//   Y/U/V[/A] planes ──[alphaclip-yuv-to-rgba]──▶ intermediate ──[alphaclip-edge]──▶ output    sidecar asks for one
//
// The same two steps as the Unity and the Godot binding and the preview page. Both effects are GENERATED from the
// master shaders (shaders/generate.py cocos); their uniforms are the master's and are described there.
//
// Each pass is drawn by a camera of its own in a render scene of its own (one quad, nothing else), so nothing of
// the user's scene, layers or cameras is involved. The cameras are enabled only for the frame after an upload.
import {
    Director, EffectAsset, Layers, Material, Node, RenderTexture, RenderingSubMesh, Texture2D, Vec2, Vec3, Vec4,
    director, gfx, renderer,
} from 'cc';
import { AC_ALPHA_KEYED, AC_ALPHA_OPAQUE, AC_MATRIX_BT601, AC_MATRIX_BT709, AC_RANGE_FULL, AC_RANGE_LIMITED, AlphaClipInfo } from './AlphaClipNative';

/** What applies when the sidecar does not say (the same defaults as the other bindings). */
export interface AlphaClipColorDefaults {
    bt709: boolean;
    fullRange: boolean;
    chromaLeft: boolean;
}

/**
 * How each texture of the two effects must be sampled: the `// filter:` notes of the master shaders. In Cocos the
 * filter belongs to the texture, not to the shader, so it is applied here (core/tests/test_cocos.py compares this
 * table with the master sources).
 */
export const ALPHACLIP_SAMPLER_FILTERS: Record<string, 'nearest' | 'linear'> = {
    uTexY: 'nearest',
    uTexU: 'linear',
    uTexV: 'linear',
    uTexA: 'nearest',
    uTexLut: 'linear',
    uTex: 'nearest',
};

function applyFilter (tex: Texture2D | RenderTexture, name: string): void {
    const f = ALPHACLIP_SAMPLER_FILTERS[name] === 'linear' ? Texture2D.Filter.LINEAR : Texture2D.Filter.NEAREST;
    tex.setFilters(f, f);
    tex.setWrapMode(Texture2D.WrapMode.CLAMP_TO_EDGE, Texture2D.WrapMode.CLAMP_TO_EDGE);
}

function makePlane (width: number, height: number, format: gfx.Format, name: string, fill: Uint8Array): Texture2D {
    const tex = new Texture2D();
    // Single-channel, never sRGB, no mipmaps.
    tex.reset({ width, height, format: format as any, mipmapLevel: 1 });
    tex.setMipFilter(Texture2D.Filter.NONE);
    applyFilter(tex, name);
    tex.uploadData(fill);
    return tex;
}

/** One pass: a quad that fills an orthographic camera's view, drawn into `target`. */
class Pass {
    material: Material;
    target: RenderTexture;
    private _scene: renderer.RenderScene;
    private _camera: renderer.scene.Camera;
    private _model: renderer.scene.Model;
    private _cameraNode: Node;
    private _quadNode: Node;
    private _mesh: RenderingSubMesh;

    constructor (name: string, width: number, height: number, effect: EffectAsset, priority: number) {
        const root = director.root!;
        const device = root.device;

        this.target = new RenderTexture();
        this.target.reset({ width, height });   // RGBA8, not sRGB: the shader's values are stored as they are
        this.target.setWrapMode(Texture2D.WrapMode.CLAMP_TO_EDGE, Texture2D.WrapMode.CLAMP_TO_EDGE);

        this.material = new Material();
        this.material.initialize({ effectAsset: effect });

        // The quad: x from -aspect to +aspect, y from -1 to +1; a_texCoord is the picture coordinate, (0,0) at the
        // top-left corner.
        const aspect = width / height;
        const vertices = new Float32Array([
            -aspect, 1, 0, 0, 0,
            aspect, 1, 0, 1, 0,
            -aspect, -1, 0, 0, 1,
            aspect, -1, 0, 1, 1,
        ]);
        const stride = 5 * Float32Array.BYTES_PER_ELEMENT;
        const vb = device.createBuffer(new gfx.BufferInfo(
            gfx.BufferUsageBit.VERTEX | gfx.BufferUsageBit.TRANSFER_DST, gfx.MemoryUsageBit.DEVICE, vertices.byteLength, stride,
        ));
        vb.update(vertices);
        const indices = new Uint16Array([0, 2, 1, 1, 2, 3]);
        const ib = device.createBuffer(new gfx.BufferInfo(
            gfx.BufferUsageBit.INDEX | gfx.BufferUsageBit.TRANSFER_DST, gfx.MemoryUsageBit.DEVICE, indices.byteLength, Uint16Array.BYTES_PER_ELEMENT,
        ));
        ib.update(indices);
        const attributes = [
            new gfx.Attribute(gfx.AttributeName.ATTR_POSITION, gfx.Format.RGB32F),
            new gfx.Attribute(gfx.AttributeName.ATTR_TEX_COORD, gfx.Format.RG32F),
        ];
        this._mesh = new RenderingSubMesh([vb], attributes, gfx.PrimitiveMode.TRIANGLE_LIST, ib);
        this._mesh.subMeshIdx = 0;

        this._scene = root.createScene({ name });
        this._quadNode = new Node(`${name}-quad`);
        this._quadNode.layer = Layers.Enum.DEFAULT;
        this._model = root.createModel<renderer.scene.Model>(renderer.scene.Model);
        this._model.node = this._model.transform = this._quadNode;
        this._model.initSubModel(0, this._mesh, this.material);
        this._model.visFlags = Layers.Enum.DEFAULT;
        this._model.enabled = true;
        this._scene.addModel(this._model);

        this._cameraNode = new Node(`${name}-camera`);
        this._cameraNode.setPosition(new Vec3(0, 0, 1));
        this._camera = new renderer.scene.Camera(device);
        this._camera.initialize({
            name,
            node: this._cameraNode,
            projection: renderer.scene.CameraProjection.ORTHO,
            window: this.target.window,
            priority,
        });
        this._camera.orthoHeight = 1;
        this._camera.nearClip = 0.1;
        this._camera.farClip = 10;
        this._camera.clearFlag = gfx.ClearFlagBit.ALL;
        this._camera.clearColor = new gfx.Color(0, 0, 0, 0);
        this._camera.visibility = Layers.Enum.DEFAULT;
        this._scene.addCamera(this._camera);
        this._camera.enabled = false;
    }

    /** Draw this pass once, with the next frame the engine renders. */
    request (): void {
        this._camera.enabled = true;
        this._camera.update(true);
    }

    done (): void {
        this._camera.enabled = false;
    }

    destroy (): void {
        const root = director.root;
        this._scene.removeCamera(this._camera);
        this._camera.destroy();
        this._scene.removeModel(this._model);
        if (root) {
            root.destroyModel(this._model);
            root.destroyScene(this._scene);
        }
        this._mesh.destroy();   // destroys the vertex and the index buffer it was given
        this.material.destroy();
        this.target.destroy();
        this._cameraNode.destroy();
        this._quadNode.destroy();
    }
}

let liveTextures = 0;

export class AlphaClipTexture {
    /** Number of AlphaClipTexture objects that were set up and not destroyed yet (for leak checks). */
    static get liveCount (): number { return liveTextures; }

    private _info: AlphaClipInfo;
    private _planes: Texture2D[] = [];
    private _texY: Texture2D;
    private _texU: Texture2D;
    private _texV: Texture2D;
    private _texA: Texture2D | null = null;
    private _lut: Texture2D | null = null;
    private _pre: Pass | null = null;   // the first pass when an edge pass follows it
    private _out: Pass;
    private _pending = false;
    private _drawing = false;
    private _framesShown = 0;
    private _destroyed = false;

    constructor (info: AlphaClipInfo, lut: Uint8Array | null, defaults: AlphaClipColorDefaults,
        yuvEffect: EffectAsset, edgeEffect: EffectAsset) {
        this._info = info;
        const w = info.width; const h = info.height; const cw = (w + 1) >> 1; const ch = (h + 1) >> 1;
        const pw = info.contentW; const ph = info.contentH; const pcw = (pw + 1) >> 1; const pch = (ph + 1) >> 1;

        // Nothing to show before the first frame: black, fully transparent where the clip has an alpha plane.
        this._texY = makePlane(w, h, gfx.Format.R8, 'uTexY', new Uint8Array(w * h));
        this._texU = makePlane(cw, ch, gfx.Format.R8, 'uTexU', new Uint8Array(cw * ch).fill(128));
        this._texV = makePlane(cw, ch, gfx.Format.R8, 'uTexV', new Uint8Array(cw * ch).fill(128));
        this._planes.push(this._texY, this._texU, this._texV);
        if (info.hasAlphaPlane) {
            this._texA = makePlane(w, h, gfx.Format.R8, 'uTexA', new Uint8Array(w * h));
            this._planes.push(this._texA);
        }
        if (info.alphaMode === AC_ALPHA_KEYED && lut) {
            this._lut = makePlane(1024, 32, gfx.Format.RGBA8, 'uTexLut', lut);
            this._planes.push(this._lut);
        }

        // The same rule as every binding: the edge pass runs iff the clip is not opaque and asks for it.
        const edge = info.alphaMode !== AC_ALPHA_OPAQUE && (info.edgeWeight0 < 1 || info.edgeDenoise > 0);
        const first = new Pass('alphaclip-yuv', pw, ph, yuvEffect, edge ? -1001 : -1000);
        const m = first.material;
        const full = info.colorRange === AC_RANGE_FULL || (info.colorRange !== AC_RANGE_LIMITED && defaults.fullRange);
        const bt709 = info.matrix === AC_MATRIX_BT709 || (info.matrix !== AC_MATRIX_BT601 && defaults.bt709);
        m.setProperty('uTexY', this._texY);
        m.setProperty('uTexU', this._texU);
        m.setProperty('uTexV', this._texV);
        if (this._texA) { m.setProperty('uTexA', this._texA); }
        if (this._lut) { m.setProperty('uTexLut', this._lut); }
        m.setProperty('uYuvRange', full ? new Vec4(0, 1, 1, 0) : new Vec4(16 / 255, 255 / 219, 255 / 224, 0));
        m.setProperty('uYuvCoeff', bt709 ? new Vec4(1.5748, 0.187324, 0.468124, 1.8556) : new Vec4(1.402, 0.344136, 0.714136, 1.772));
        m.setProperty('uChromaShift', defaults.chromaLeft ? 0.25 : 0);
        m.setProperty('uChromaTexel', new Vec2(1 / cw, 1 / ch));
        m.setProperty('uContentRect', new Vec4(pw / w, ph / h, info.alphaX / w, info.alphaY / h));
        m.setProperty('uChromaClamp', new Vec4(0.5 / cw, 0.5 / ch, (pcw - 0.5) / cw, (pch - 0.5) / ch));
        m.setProperty('uAlphaMode', info.alphaMode);
        m.setProperty('uPremultiplied', info.premultiplied ? 1 : 0);
        // Cocos draws 2D on encoded (sRGB) values, like a Unity Gamma project and Godot's 2D: no conversion to linear.
        m.setProperty('uLinearOutput', 0);

        if (edge) {
            this._pre = first;
            applyFilter(first.target, 'uTex');
            this._out = new Pass('alphaclip-edge', pw, ph, edgeEffect, -1000);
            const e = this._out.material;
            e.setProperty('uTex', first.target);
            e.setProperty('uTexel', new Vec2(1 / pw, 1 / ph));
            e.setProperty('uEdgeWeights', new Vec3(info.edgeWeight0, info.edgeWeight1, info.edgeWeight2));
            e.setProperty('uEdgeDenoise', info.edgeDenoise);
            e.setProperty('uLinearOutput', 0);
        } else {
            this._out = first;
        }
        this._out.target.setFilters(Texture2D.Filter.LINEAR, Texture2D.Filter.LINEAR);
        liveTextures++;
        director.on(Director.EVENT_BEFORE_DRAW, this._beforeDraw, this);
        director.on(Director.EVENT_AFTER_DRAW, this._afterDraw, this);
        // Draw once with nothing in it, so the picture starts out transparent rather than undefined.
        this._request();
    }

    /** The picture: premultiplied RGBA, contentW x contentH. Draw it with the blend One / OneMinusSrcAlpha. */
    get output (): RenderTexture { return this._out.target; }
    /** What the first pass drew when an edge pass follows it (tests look at it); null without an edge pass. */
    get firstPass (): RenderTexture | null { return this._pre ? this._pre.target : null; }
    get hasEdgePass (): boolean { return this._pre !== null; }
    get info (): AlphaClipInfo { return this._info; }
    /** Number of frames uploaded so far. */
    get framesShown (): number { return this._framesShown; }
    /** True from an upload until the engine has drawn the frame that shows it. */
    get pending (): boolean { return this._pending; }

    /** Uploads one decoded frame (tightly packed planes) and schedules the passes for the next draw. */
    upload (y: Uint8Array, u: Uint8Array, v: Uint8Array, a: Uint8Array | null): void {
        if (this._destroyed) { return; }
        this._texY.uploadData(y);
        this._texU.uploadData(u);
        this._texV.uploadData(v);
        if (this._texA && a) { this._texA.uploadData(a); }
        this._framesShown++;
        this._request();
    }

    destroy (): void {
        if (this._destroyed) { return; }
        this._destroyed = true;
        director.off(Director.EVENT_BEFORE_DRAW, this._beforeDraw, this);
        director.off(Director.EVENT_AFTER_DRAW, this._afterDraw, this);
        if (this._pre) { this._pre.destroy(); }
        this._out.destroy();
        for (const t of this._planes) { t.destroy(); }
        this._planes.length = 0;
        liveTextures--;
    }

    private _request (): void {
        this._pending = true;
        if (this._pre) { this._pre.request(); }
        this._out.request();
    }

    // A request counts for the first frame whose drawing starts after it: one made after the engine began to draw
    // (from a late callback) waits for the next frame instead of being switched off undrawn.
    private _beforeDraw (): void {
        this._drawing = this._pending;
    }

    private _afterDraw (): void {
        if (!this._drawing) { return; }
        this._drawing = false;
        this._pending = false;
        if (this._pre) { this._pre.done(); }
        this._out.done();
    }
}
