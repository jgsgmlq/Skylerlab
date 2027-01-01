// web/ 的页面脚本在 IIFE 里互通的全局变量。F2 换成 ES 模块后这个文件应该消失。
export {};

declare global {
  interface Window {
    HUB: any;
    HUB_DATA: any;
    HUB_LAZY: any;
    HUB_COMMON: any;
    HUB_DOCS: any;
    HUB_HOME: any;
    HUB_API: any;
    HUB_ROUTE: any;
    HubPress: any;
  }
}

declare const HUB: any;
declare const HUB_DATA: any;
declare const HUB_LAZY: any;
declare const HUB_COMMON: any;
declare const HUB_DOCS: any;
declare const HUB_HOME: any;
declare const HUB_API: any;
declare const HUB_ROUTE: any;
