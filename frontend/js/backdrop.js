// Parallax scenes behind the piano roll: a few original, procedural scenes made of plain rectangles in layers. Each
// layer scrolls left with the song, slower than the notes (far layers slowest), and wraps round. A frame is only rect
// fills on the roll's own canvas, which the roll repaints anyway, so a scene adds no repaint area.
export const SCENES = [
    { id: "none", label: "Plain" },
    { id: "hills", label: "Rolling hills" },
    { id: "skyline", label: "City at night" },
    { id: "stars", label: "Starfield" },
];
const SCENE_KEY = "karaoke.backdrop";
/** The scene the player chose last time; the plain roll when none was chosen, storage is blocked or the scene is gone. */
export function loadScene(storage = globalThis.localStorage) {
    let saved = null;
    try {
        saved = storage?.getItem(SCENE_KEY);
    }
    catch {
        // storage blocked: the plain roll
    }
    return SCENES.find((s) => s.id === saved)?.id ?? "none";
}
export function saveScene(id, storage = globalThis.localStorage) {
    try {
        storage?.setItem(SCENE_KEY, id);
    }
    catch {
        // storage unavailable: the choice only lasts for this page
    }
}
/** The design tokens (tokens.css) each kind of scene mark is painted in. */
export const SCENE_TOKENS = { far: "--scene-far", near: "--scene-near", starFar: "--scene-star-far", starNear: "--scene-star-near" };
/** The tokens' dark values, for a page whose styles cannot be read: dim, close to the roll's background. */
const FALLBACK = { far: "#141a33", near: "#1c2444", starFar: "#2a3260", starNear: "#3a4478" };
/** The scene's colours, read from the page's tokens (`read` gives a custom property's value, "" when unset). */
export function sceneColors(read) {
    const colors = { ...FALLBACK };
    for (const key of Object.keys(SCENE_TOKENS))
        colors[key] = read(SCENE_TOKENS[key]).trim() || FALLBACK[key];
    return colors;
}
/** A small seeded random generator (mulberry32), so a scene comes out the same every time. */
function seeded(seed) {
    let a = seed >>> 0;
    return () => {
        a = (a + 0x6d2b79f5) >>> 0;
        let t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}
/** Columns standing on the bottom edge, `step` wide, as tall as `heightAt` says. */
function columns(width, height, step, heightAt) {
    const blocks = [];
    for (let x = 0; x < width; x += step) {
        const h = Math.max(1, Math.min(height, Math.round(heightAt(x))));
        blocks.push({ x, y: height - h, w: step, h });
    }
    return blocks;
}
const pick = (random, [least, most]) => least + random() * (most - least);
/** Towers standing side by side on the bottom edge: widths in pixels, heights as fractions of the stage. */
function towers(width, height, random, widths, heights) {
    const blocks = [];
    for (let x = 0; x < width;) {
        const w = Math.round(pick(random, widths));
        const h = Math.round(height * pick(random, heights));
        blocks.push({ x, y: height - h, w, h });
        x += w + Math.round(pick(random, [0, 8]));
    }
    return blocks;
}
/** Square stars scattered over the upper part of the stage. */
function stars(width, height, random, count, side) {
    return Array.from({ length: count }, () => ({
        x: Math.floor(random() * width),
        y: Math.floor(random() * (height * 0.8 - side)),
        w: side,
        h: side,
    }));
}
/** The layers of a scene for a stage of this size, far (slowest) first. */
export function sceneLayers(id, width, height, colors = FALLBACK) {
    switch (id) {
        case "hills": {
            const wave = (x, scale, phase) => scale * height * (0.5 + 0.25 * Math.sin((2 * Math.PI * x) / width + phase) + 0.15 * Math.sin((6 * Math.PI * x) / width));
            return [
                { speed: 0.1, color: colors.far, blocks: columns(width, height, 16, (x) => wave(x, 0.6, 0)) },
                { speed: 0.3, color: colors.near, blocks: columns(width, height, 24, (x) => wave(x, 0.35, 2)) },
            ];
        }
        case "skyline": {
            const random = seeded(7);
            return [
                { speed: 0.12, color: colors.far, blocks: towers(width, height, random, [30, 70], [0.3, 0.6]) },
                { speed: 0.35, color: colors.near, blocks: towers(width, height, random, [50, 110], [0.15, 0.35]) },
            ];
        }
        case "stars": {
            const random = seeded(11);
            return [
                { speed: 0.05, color: colors.starFar, blocks: stars(width, height, random, 40, 2) },
                { speed: 0.2, color: colors.starNear, blocks: stars(width, height, random, 25, 3) },
            ];
        }
        default:
            return [];
    }
}
/**
 * The scene to paint for a choice and stage size, or null for the plain roll. Layers are made once per scene and
 * size, so a frame costs only the rect fills; `still` is asked only when there is a scene.
 */
export function sceneMaker(colors) {
    let made = null;
    return (id, width, height, still) => {
        if (id === "none")
            return null;
        if (made?.id !== id || made.width !== width || made.height !== height)
            made = { id, width, height, layers: sceneLayers(id, width, height, colors) };
        return { layers: made.layers, still: still() };
    };
}
/** Paint the layers at song time `t`: each moved left by its share of the notes' travel, wrapping round the stage. */
export function drawBackdrop(ctx, layers, t, { width, pxPerSec, still }) {
    for (const layer of layers) {
        let offset = still ? 0 : (layer.speed * pxPerSec * t) % width;
        if (offset < 0)
            offset += width; // before the song starts
        ctx.fillStyle = layer.color;
        for (const b of layer.blocks) {
            for (const shift of [-width, 0, width]) {
                const x = b.x - offset + shift;
                if (x < width && x + b.w > 0)
                    ctx.fillRect(x, b.y, b.w, b.h);
            }
        }
    }
}
