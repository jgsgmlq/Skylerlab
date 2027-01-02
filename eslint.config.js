// ESLint 的配置。管 web/ 的手写脚本和 tools/ 里的开发脚本。web/wander.js 是 esbuild 的产物，wander/ 有自己的构建，都不在这里管。
//
// 只在开发时跑：npm run lint。浏览器拿到的文件不经过它。
import js from '@eslint/js';
import globals from 'globals';

// web/ 的页面脚本写在 IIFE 里，靠几个全局变量互通（boot.js 建的 HUB_DATA 等，app.js 导出的 HUB）。
// F2 换成 ES 模块之后这张表应该变空，变空就是迁移做完了。
const webGlobals = {
  HUB: 'readonly',
  HUB_DATA: 'readonly',
  HUB_LAZY: 'readonly',
  HUB_COMMON: 'readonly',
  HUB_DOCS: 'readonly',
  HUB_HOME: 'readonly',
  HUB_API: 'readonly',
  HUB_ROUTE: 'readonly',
};

export default [
  {
    ignores: ['**/node_modules/**', 'web/wander.js', 'frontend/**', 'wander/**', 'docs/**', 'data/**', 'backend/**'],
  },
  {
    files: ['web/**/*.js'],
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: 'script',
      globals: { ...globals.browser, ...webGlobals },
    },
    rules: {
      ...js.configs.recommended.rules,
      // 同一个作用域里两个同名函数：2027-01-01 的 jobHTML / goJob 让课题的确认底片空白、开始失效，没有任何报错。
      'no-redeclare': 'error',
      // 中文排版里的全角空格写在字符串和模板里，是正文。
      'no-irregular-whitespace': [
        'error',
        { skipStrings: true, skipTemplates: true, skipRegExps: true, skipComments: true },
      ],
      // 空的 catch 是有意的「忽略这个错」。
      'no-empty': ['error', { allowEmptyCatch: true }],
      // B1（2027-01-01）不动 web/ 的页面文件，所以这两条先只警告。警告数有基线：package.json 里 lint 的 --max-warnings，
      // 只许变少，到 F0 清零，然后把它们改回 error。
      'no-unused-vars': ['warn', { args: 'none', caughtErrors: 'none' }],
      'no-useless-escape': 'warn',
    },
  },
  // F1 起新写的模块：接口客户端（core/）和各域的接口模块（endpoints/）。按模块解析，页面的全局只读
  {
    files: ['web/core/**/*.js', 'web/endpoints/**/*.js'],
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: 'module',
      globals: { ...globals.browser, ...webGlobals },
    },
    rules: {
      ...js.configs.recommended.rules,
      'no-redeclare': 'error',
      'no-irregular-whitespace': [
        'error',
        { skipStrings: true, skipTemplates: true, skipRegExps: true, skipComments: true },
      ],
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unused-vars': ['warn', { args: 'none', caughtErrors: 'none' }],
      'no-useless-escape': 'warn',
    },
  },
  {
    files: ['tools/**/*.mjs', 'eslint.config.js'],
    languageOptions: {
      ecmaVersion: 2023,
      sourceType: 'module',
      globals: { ...globals.node },
    },
    rules: {
      ...js.configs.recommended.rules,
    },
  },
];
