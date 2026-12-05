import { createPackage } from '@electron/asar';
import { cp, mkdir, copyFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const desktop = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const stage = path.join(desktop, 'build', 'electron-app');
await mkdir(stage, { recursive: true });
await cp(path.join(desktop, 'electron'), stage, { recursive: true });
await copyFile(path.join(desktop, '..', 'surf_chat', 'static', 'brand', 'surf-logo.png'), path.join(stage, 'icon.png'));
await writeFile(path.join(stage, 'package.json'), JSON.stringify({ name: 'surf-chat', productName: 'Surf Chat', version: '2.0.0', main: 'main.cjs' }));
await createPackage(stage, path.join(desktop, 'build', 'app.asar'));
console.log('Packed desktop/build/app.asar');
