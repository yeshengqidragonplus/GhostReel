// The demo: two transparent clips over a moving checkerboard, so that transparency is visible.
//   left   samples/m4/native_premul   real alpha (native_alpha), colour stored premultiplied
//   right  samples/m7/keyed_green_warm   shot against a green screen, keyed by the lookup table (keyed)
// Both loop. Everything is built in code; the clips are in assets/resources/clips.
import {
    Asset, Color, Graphics, JsonAsset, Label, Layers, Node, RenderTexture, Sprite, UITransform, Vec3, error, game, native, resources, tween, view,
} from 'cc';
import { AlphaClipPlayer } from '../alphaclip/AlphaClipPlayer';
import { deviceFacts, framesDrawn, makeScreenStage, sleep, writeBytes } from './Stage';

function load<T extends Asset> (path: string, type: new () => T): Promise<T> {
    return new Promise<T>((resolve, reject) => {
        resources.load(path, type as any, (err: Error | null, asset: T) => (err ? reject(err) : resolve(asset)));
    });
}

function addLabel (parent: Node, text: string, x: number, y: number): Label {
    const node = new Node('label');
    node.layer = Layers.Enum.UI_2D;
    parent.addChild(node);
    node.setPosition(x, y, 0);
    node.addComponent(UITransform);
    const label = node.addComponent(Label);
    label.string = text;
    label.fontSize = 20;
    label.lineHeight = 24;
    label.color = new Color(20, 20, 20, 255);
    return label;
}

async function addClip (parent: Node, name: string, x: number, y: number, scale: number, caption: string): Promise<AlphaClipPlayer | null> {
    const node = new Node(name);
    node.layer = Layers.Enum.UI_2D;
    parent.addChild(node);
    node.setPosition(x, y, 0);
    node.setScale(scale, scale, 1);
    node.addComponent(UITransform);
    const sprite = node.addComponent(Sprite);
    const player = node.addComponent(AlphaClipPlayer);
    player.playOnLoad = false;
    player.loop = true;
    player.targetSprite = sprite;
    const label = addLabel(parent, caption, x, y - 100 * scale - 40);
    try {
        const clip = await load(`clips/${name}`, Asset);
        const meta = await load(`clips/${name}.acmeta`, JsonAsset);
        if (await player.open(clip, meta)) {
            player.play();
            return player;
        }
        label.string = `${caption}\n${player.lastError}`;
    } catch (e) {
        label.string = `${caption}\n${(e as Error).message}`;
        error(`AlphaClip demo: ${(e as Error).message}`);
    }
    return null;
}

/**
 * `shotPath`: instead of running on, draw the screen into a texture after `shotSeconds`, write it as raw RGBA to
 * that path (and a .json with its size next to it) and quit: a screenshot without a screen.
 */
export async function runDemo (host: Node, shotPath = '', shotSeconds = 1.2): Promise<void> {
    const { root, camera } = makeScreenStage(host, new Color(235, 235, 235, 255));

    // A checkerboard that drifts: what shows through the clips changes all the time.
    const board = new Node('checkerboard');
    board.layer = Layers.Enum.UI_2D;
    root.addChild(board);
    board.addComponent(UITransform);
    const g = board.addComponent(Graphics);
    const cell = 40;
    for (let iy = -12; iy < 12; iy++) {
        for (let ix = -20; ix < 20; ix++) {
            if ((ix + iy) & 1) {
                g.fillColor = (ix & 2) ? new Color(70, 110, 200, 255) : new Color(200, 90, 60, 255);
                g.rect(ix * cell, iy * cell, cell, cell);
                g.fill();
            }
        }
    }
    tween(board).repeatForever(tween<Node>().by(4, { position: new Vec3(2 * cell, 2 * cell, 0) }).by(0, { position: new Vec3(-2 * cell, -2 * cell, 0) })).start();

    addLabel(root, `AlphaClip ${AlphaClipPlayer.coreVersion || '(no native core here)'}  ·  Cocos Creator`, 0, 320);
    await addClip(root, 'native_premul', -310, 10, 1.7, 'native_alpha (real transparency)');
    await addClip(root, 'keyed_green_warm', 310, 10, 1.7, 'keyed (green screen + lookup table)');

    if (shotPath) {
        await sleep(shotSeconds);
        const size = view.getVisibleSizeInPixel();
        const shot = new RenderTexture();
        shot.reset({ width: Math.round(size.width), height: Math.round(size.height) });
        camera.targetTexture = shot;
        await framesDrawn(2);
        const pixels = shot.readPixels();
        const ok = !!pixels && writeBytes(shotPath, pixels);
        native.fileUtils.writeStringToFile(JSON.stringify({
            ok, width: shot.width, height: shot.height, rows_bottom_first: (deviceFacts().screen_space_sign_y as number) > 0, device: deviceFacts(),
        }), `${shotPath}.json`);
        camera.targetTexture = null;
        await framesDrawn(1);
        shot.destroy();
        game.end();
    }
}
