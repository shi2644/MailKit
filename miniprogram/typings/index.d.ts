/**
 * 极简微信小程序全局类型声明。
 *
 * DevTools 编译 TypeScript 不依赖这些声明；这里只提供宽松类型，
 * 避免引入 npm 依赖。后续如需完整 API 类型，可安装
 * miniprogram-api-typings 并删除本文件。
 */

declare const wx: Record<string, Function>;

declare function App(options: Record<string, unknown>): void;

declare function Page(options: Record<string, unknown>): void;

declare function Component(options: Record<string, unknown>): void;

declare function getCurrentPages(): Array<Record<string, unknown>>;
