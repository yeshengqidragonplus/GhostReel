// Small helpers shared by the demo and the test runner: 2D stages built in code (the scene file holds one node only).
import { Camera, Canvas, Color, Director, Layers, Node, RenderRoot2D, RenderTexture, UITransform, director, gfx, native, view } from 'cc';

/** Resolves after the engine has drawn `count` more frames. */
export function framesDrawn (count = 1): Promise<void> {
    return new Promise<void>((resolve) => {
        let left = count;
        const tick = (): void => {
            if (--left <= 0) {
                director.off(Director.EVENT_AFTER_DRAW, tick);
                resolve();
            }
        };
        director.on(Director.EVENT_AFTER_DRAW, tick);
    });
}

export function sleep (seconds: number): Promise<void> {
    return new Promise<void>((resolve) => { setTimeout(resolve, seconds * 1000); });
}

/** The on-screen 2D stage: a Canvas that follows the window, with its own camera. */
export function makeScreenStage (parent: Node, background: Color): { root: Node, camera: Camera } {
    const root = new Node('Canvas');
    root.layer = Layers.Enum.UI_2D;
    parent.addChild(root);
    root.addComponent(UITransform);
    const cameraNode = new Node('Camera');
    cameraNode.layer = Layers.Enum.UI_2D;
    root.addChild(cameraNode);
    cameraNode.setPosition(0, 0, 1000);
    const camera = cameraNode.addComponent(Camera);
    camera.projection = Camera.ProjectionType.ORTHO;
    camera.near = 1;
    camera.far = 2000;
    camera.visibility = Layers.Enum.UI_2D;
    camera.clearFlags = Camera.ClearFlag.SOLID_COLOR;
    camera.clearColor = background;
    const canvas = root.addComponent(Canvas);
    canvas.cameraComponent = camera;
    canvas.alignCanvasWithScreen = true;
    return { root, camera };
}

/** The private layer of off-screen stages: no on-screen camera of this project looks at it. */
export const OFFSCREEN_LAYER = 1 << 19;

/**
 * An off-screen 2D stage of exactly width x height pixels, drawn into a render texture over a plain background:
 * one unit is one pixel, (0,0) is the centre. Children must be on OFFSCREEN_LAYER.
 * `existing`: draw into this render texture (of the same size) instead of making a new one; the caller keeps it.
 */
export function makeOffscreenStage (parent: Node, width: number, height: number, background: Color, existing?: RenderTexture): { root: Node, camera: Camera, target: RenderTexture } {
    const target = existing || new RenderTexture();
    if (!existing) { target.reset({ width, height }); }
    const root = new Node('OffscreenStage');
    root.layer = OFFSCREEN_LAYER;
    parent.addChild(root);
    root.addComponent(UITransform).setContentSize(width, height);
    root.addComponent(RenderRoot2D);
    const cameraNode = new Node('OffscreenCamera');
    cameraNode.layer = OFFSCREEN_LAYER;
    root.addChild(cameraNode);
    cameraNode.setPosition(0, 0, 1000);
    const camera = cameraNode.addComponent(Camera);
    camera.projection = Camera.ProjectionType.ORTHO;
    camera.orthoHeight = height / 2;
    camera.near = 1;
    camera.far = 2000;
    camera.visibility = OFFSCREEN_LAYER;
    camera.clearFlags = Camera.ClearFlag.SOLID_COLOR;
    camera.clearColor = background;
    camera.priority = -10;   // after the players' passes (-1000), before the screen
    camera.targetTexture = target;
    return { root, camera, target };
}

/** Facts about the graphics device that the tests record. */
export function deviceFacts (): Record<string, unknown> {
    const device = director.root!.device;
    return {
        gfx_api: device.gfxAPI as number,   // gfx.API: 2 = GLES3, 4 = Vulkan
        renderer: device.renderer,
        vendor: device.vendor,
        clip_space_sign_y: device.capabilities.clipSpaceSignY,
        screen_space_sign_y: device.capabilities.screenSpaceSignY,
        clip_space_min_z: device.capabilities.clipSpaceMinZ,
        window: [view.getVisibleSizeInPixel().width, view.getVisibleSizeInPixel().height],
    };
}

export function writeBytes (path: string, data: Uint8Array): boolean {
    const buffer = data.byteOffset === 0 && data.byteLength === data.buffer.byteLength ? data.buffer : data.slice().buffer;
    return native.fileUtils.writeDataToFile(buffer as ArrayBuffer, path);
}
