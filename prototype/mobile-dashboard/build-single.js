#!/usr/bin/env node
/* 生成单文件离线演示 HTML：内联 CSS/JS/虚构数据，无任何外部引用。 */
'use strict';
const fs = require('fs');
const path = require('path');
const dir = __dirname;
const read = (f) => fs.readFileSync(path.join(dir, f), 'utf8');
let html = read('index.html');
const css = read('styles.css');
const js = ['data.js', 'core.js', 'app.js'].map((f) => '/* ===== ' + f + ' ===== */\n' + read(f)).join('\n;\n');
html = html.replace('<link rel="stylesheet" href="styles.css">', '<style>\n' + css + '\n</style>');
html = html.replace(/<script src="data\.js"><\/script>\s*<script src="core\.js"><\/script>\s*<script src="app\.js"><\/script>/,
  () => '<script>\n' + js + '\n</script>');
html = html.replace('<title>演示 · 分时段持仓看板（虚构数据）</title>',
  '<title>演示 · 分时段持仓看板（虚构数据 · 单文件离线版）</title>\n<meta name="demo-single" content="true">');
const external = /<link\b[^>]*href=|<script\b[^>]*src=|@import|url\(\s*['"]?https?:/i;
if (external.test(html)) {
  console.error('single-file build contains external references');
  process.exit(1);
}
fs.writeFileSync(path.join(dir, 'demo-single.html'), html, 'utf8');
console.log('wrote demo-single.html', html.length, 'bytes; external refs: none');
