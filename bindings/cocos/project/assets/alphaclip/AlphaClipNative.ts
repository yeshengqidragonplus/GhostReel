// The script side of the AlphaClip native plugin (native/plugins/alphaclip): the object `alphaclipNative` that the
// plugin registers, with its types. It exists on native platforms only (Android, Windows ...): in the editor's
// preview and in web builds alphaClipNative() returns null and AlphaClipPlayer reports that it cannot play.
//
// The functions are thin wrappers of the core's C ABI (core/include/alphaclip.h says what each ac_* call does).
// Players are numbers (handles > 0); nothing is garbage collected: close() what you open().

/** ac_status. */
export const AC_OK = 0;
export const AC_AGAIN = 1;
export const AC_END = 9;

/** ac_alpha_mode. */
export const AC_ALPHA_OPAQUE = 0;
export const AC_ALPHA_PACKED_RIGHT = 1;
export const AC_ALPHA_PACKED_BOTTOM = 2;
export const AC_ALPHA_NATIVE = 3;
export const AC_ALPHA_KEYED = 4;

/** ac_info.color_range / ac_info.matrix. */
export const AC_RANGE_LIMITED = 1;
export const AC_RANGE_FULL = 2;
export const AC_MATRIX_BT601 = 1;
export const AC_MATRIX_BT709 = 2;

/** ac_info, field for field. */
export interface AlphaClipInfo {
    width: number;          // coded size: the size of the Y and A planes
    height: number;
    contentW: number;       // the picture's size (smaller than the coded size in the packed modes)
    contentH: number;
    durationUs: number;
    fps: number;
    hasAlphaPlane: number;
    packetCount: number;
    loopPeriodUs: number;
    alphaMode: number;
    premultiplied: number;
    colorRange: number;
    matrix: number;
    loopHint: number;
    alphaX: number;
    alphaY: number;
    lutSize: number;
    edgeShrink: number;
    edgeFeather: number;
    edgeDenoise: number;
    edgeWeight0: number;
    edgeWeight1: number;
    edgeWeight2: number;
}

export interface AlphaClipStats {
    framesDecoded: number;
    framesAcquired: number;
    framesDropped: number;
    decodeTimeUs: number;
    framesQueued: number;
    reachedEnd: number;
}

export interface AlphaClipNativeApi {
    /** The core's version string, e.g. "0.1.0-m7". */
    version(): string;
    /**
     * Opens a clip. `source` is a file path the engine can read (an asset's nativeUrl works, also inside an APK) or
     * the bytes of the .webm (they are copied). `meta` is the sidecar text or null. Returns a handle, or 0: then
     * openStatus() and lastError() say why.
     */
    open(source: string | ArrayBuffer | ArrayBufferView, meta: string | null): number;
    openStatus(): number;
    /** The player's last failure; without a valid handle, the reason the last open() failed. */
    lastError(handle?: number): string;
    close(handle: number): void;
    /** Number of open clips: 0 when nothing was left behind. */
    liveCount(): number;
    info(handle: number): AlphaClipInfo | null;
    /** The keyed clip's lookup table, 1024 x 32 RGBA (a copy), or null. */
    lut(handle: number): Uint8Array | null;
    /** Starts the decode thread. After it decodeNext() is refused. */
    start(handle: number): number;
    setLoop(handle: number, enable: boolean): number;
    setQueueDepth(handle: number, depth: number): number;
    seek(handle: number, ptsUs: number): number;
    /**
     * The newest decoded frame with pts <= clockUs, copied as tightly packed rows into the given buffers
     * (y, a: width x height; u, v: ((width+1)/2) x ((height+1)/2)). AC_OK, AC_AGAIN (keep showing the last frame),
     * AC_END, or an error.
     */
    acquire(handle: number, clockUs: number, y: Uint8Array, u: Uint8Array, v: Uint8Array, a: Uint8Array | null): number;
    /** Decodes the next frame in stream order on the calling thread (no clock); only before start(). */
    decodeNext(handle: number, y: Uint8Array, u: Uint8Array, v: Uint8Array, a: Uint8Array | null): number;
    /** pts of the frame the last successful acquire() / decodeNext() copied out, in microseconds. */
    framePts(handle: number): number;
    stats(handle: number): AlphaClipStats | null;
}

export function alphaClipNative (): AlphaClipNativeApi | null {
    const api = (globalThis as any).alphaclipNative;
    return api && typeof api.open === 'function' ? api as AlphaClipNativeApi : null;
}
