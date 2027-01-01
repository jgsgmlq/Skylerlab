// 仓库根目录，给 tools/ 里的脚本共用。
import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export const ROOT = fileURLToPath(new URL('../../', import.meta.url));

/** @param {string} dir @returns {string[]} the names in a directory */
export const listFiles = (dir) => readdirSync(dir);
