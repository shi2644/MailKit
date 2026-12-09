import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(fileURLToPath(new URL("..", import.meta.url)));
const tmp = path.join(root, ".tmp");
mkdirSync(tmp, { recursive: true });
process.env.TEMP = tmp;
process.env.TMP = tmp;

const { build } = await import("vite");
await build({ root, configFile: path.join(root, "vite.config.ts") });
