/**
 * WXML -> Vue template 编译器。
 *
 * 只做语法转换，不改动小程序源码。保留 WXML 的 view/text 等标签，
 * 通过 Vue 的 isCustomElement 当作原生标签渲染，CSS 选择器无需改写。
 */

type Attr = { name: string; value: string; hasValue: boolean };

type WxmlNode =
  | { type: "element"; tag: string; attrs: Attr[]; children: WxmlNode[]; selfClosing: boolean }
  | { type: "text"; text: string }
  | { type: "comment"; text: string };

const VOID_TAGS = new Set(["input", "img", "image", "br", "hr"]);
const TAG_MAP: Record<string, string> = {
  block: "template",
  image: "img",
  picker: "wx-picker",
  switch: "wx-switch",
  "scroll-view": "wx-scroll",
  "rich-text": "wx-rich-text",
  "web-view": "wx-web-view",
};

const JS_KEYWORDS = new Set([
  "true",
  "false",
  "null",
  "undefined",
  "this",
  "new",
  "typeof",
  "in",
  "of",
  "instanceof",
  "void",
  "delete",
  "function",
  "return",
  "if",
  "else",
  "Math",
  "Date",
  "JSON",
  "String",
  "Number",
  "Boolean",
  "Array",
  "Object",
  "parseInt",
  "parseFloat",
  "isNaN",
]);

function findTagEnd(source: string, start: number): number {
  let quote: string | null = null;
  for (let index = start; index < source.length; index += 1) {
    const char = source[index];
    if (quote) {
      if (char === quote) quote = null;
    } else if (char === '"' || char === "'") {
      quote = char;
    } else if (char === ">") {
      return index;
    }
  }
  return -1;
}

function parseAttrs(source: string): Attr[] {
  const attrs: Attr[] = [];
  let index = 0;
  while (index < source.length) {
    while (index < source.length && /\s/.test(source[index])) index += 1;
    if (index >= source.length || source[index] === "/") break;
    const nameStart = index;
    while (
      index < source.length &&
      !/[\s=]/.test(source[index]) &&
      source[index] !== "/"
    ) {
      index += 1;
    }
    const name = source.slice(nameStart, index);
    if (!name) break;
    while (index < source.length && /\s/.test(source[index])) index += 1;
    if (source[index] !== "=") {
      attrs.push({ name, value: "", hasValue: false });
      continue;
    }
    index += 1;
    while (index < source.length && /\s/.test(source[index])) index += 1;
    const quote = source[index];
    if (quote === '"' || quote === "'") {
      index += 1;
      const valueStart = index;
      while (index < source.length && source[index] !== quote) index += 1;
      attrs.push({
        name,
        value: source.slice(valueStart, index),
        hasValue: true,
      });
      index += 1;
    } else {
      const valueStart = index;
      while (index < source.length && !/\s/.test(source[index])) index += 1;
      attrs.push({
        name,
        value: source.slice(valueStart, index),
        hasValue: true,
      });
    }
  }
  return attrs;
}

function parseWxml(source: string): WxmlNode[] {
  const root: WxmlNode[] = [];
  const stack: Array<{ tag: string; children: WxmlNode[] }> = [
    { tag: "#root", children: root },
  ];
  let index = 0;

  const push = (node: WxmlNode) => {
    stack[stack.length - 1].children.push(node);
  };

  while (index < source.length) {
    if (source[index] === "<") {
      if (source.startsWith("<!--", index)) {
        const end = source.indexOf("-->", index + 4);
        const stop = end === -1 ? source.length : end + 3;
        push({ type: "comment", text: source.slice(index, stop) });
        index = stop;
        continue;
      }
      if (source.startsWith("</", index)) {
        const end = findTagEnd(source, index + 2);
        if (end === -1) break;
        const tag = source
          .slice(index + 2, end)
          .trim()
          .split(/\s+/)[0]
          .toLowerCase();
        for (let depth = stack.length - 1; depth > 0; depth -= 1) {
          if (stack[depth].tag === tag) {
            stack.length = depth;
            break;
          }
        }
        index = end + 1;
        continue;
      }
      const end = findTagEnd(source, index + 1);
      if (end === -1) break;
      let raw = source.slice(index + 1, end);
      const selfClosing = /\/\s*$/.test(raw);
      if (selfClosing) raw = raw.replace(/\/\s*$/, "");
      const nameMatch = /^[a-zA-Z][\w:-]*/.exec(raw);
      if (!nameMatch) {
        index = end + 1;
        continue;
      }
      const tag = nameMatch[0].toLowerCase();
      const attrs = parseAttrs(raw.slice(nameMatch[0].length));
      const node: WxmlNode = {
        type: "element",
        tag,
        attrs,
        children: [],
        selfClosing,
      };
      push(node);
      if (!selfClosing && !VOID_TAGS.has(tag)) {
        stack.push({ tag, children: node.children });
      }
      index = end + 1;
      continue;
    }

    const next = source.indexOf("<", index);
    const stop = next === -1 ? source.length : next;
    const text = source.slice(index, stop);
    if (text) push({ type: "text", text });
    index = stop;
  }

  return root;
}

function attrOf(node: Extract<WxmlNode, { type: "element" }>, name: string): Attr | undefined {
  return node.attrs.find((attr) => attr.name === name);
}

function getAttr(node: Extract<WxmlNode, { type: "element" }>, name: string): string {
  return attrOf(node, name)?.value ?? "";
}

function hasAttr(node: Extract<WxmlNode, { type: "element" }>, name: string): boolean {
  return Boolean(attrOf(node, name));
}

function pureExpression(value: string): string | null {
  const trimmed = value.trim();
  const match = /^\{\{([\s\S]*)\}\}$/.exec(trimmed);
  if (!match) return null;
  const inner = match[1];
  if (inner.includes("{{")) return null;
  return inner.trim();
}

function hasInterpolation(value: string): boolean {
  return /\{\{[\s\S]*?\}\}/.test(value);
}

function mixedExpression(value: string): string {
  const parts: string[] = [];
  const regex = /\{\{([\s\S]*?)\}\}/g;
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(value))) {
    if (match.index > last) {
      parts.push(JSON.stringify(value.slice(last, match.index)));
    }
    parts.push(`(${match[1].trim()})`);
    last = match.index + match[0].length;
  }
  if (last < value.length) parts.push(JSON.stringify(value.slice(last)));
  return parts.length ? parts.join(" + ") : '""';
}

function toExpression(value: string): string {
  const pure = pureExpression(value);
  if (pure !== null) return pure;
  if (hasInterpolation(value)) return mixedExpression(value);
  return JSON.stringify(value);
}

function escapeAttr(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/"/g, "&quot;");
}

function camelKey(name: string): string {
  return name
    .replace(/^data-/, "")
    .replace(/-([a-z])/g, (_, char: string) => char.toUpperCase());
}

function collectIdentifiers(expression: string, identifiers: Set<string>): void {
  const cleaned = expression
    .replace(/"([^"\\]|\\.)*"/g, '""')
    .replace(/'([^'\\]|\\.)*'/g, "''");
  const matches = cleaned.match(/[A-Za-z_$][\w$]*/g) || [];
  matches.forEach((name) => {
    if (!JS_KEYWORDS.has(name)) identifiers.add(name);
  });
}

interface RenderState {
  identifiers: Set<string>;
  scoped: string[];
}

function renderChildren(children: WxmlNode[], state: RenderState): string {
  return children
    .filter((child) => {
      if (child.type !== "text") return true;
      // 丢掉纯排版的换行空白，保证 v-if / v-else 相邻。
      return !/^\s*\n\s*$/.test(child.text);
    })
    .map((child) => renderNode(child, state))
    .join("");
}

function renderNode(node: WxmlNode, state: RenderState): string {
  if (node.type === "text") return node.text;
  if (node.type === "comment") return node.text;
  return renderElement(node, state);
}

function renderElement(
  node: Extract<WxmlNode, { type: "element" }>,
  state: RenderState
): string {
  const mappedTag = TAG_MAP[node.tag] || node.tag;
  const isTemplate = mappedTag === "template";

  const forRaw = getAttr(node, "wx:for");
  const forExpr = forRaw ? pureExpression(forRaw) : null;
  const ifRaw = getAttr(node, "wx:if");
  const elifRaw = getAttr(node, "wx:elif");
  const elseAttr = attrOf(node, "wx:else");

  const directives: string[] = [];
  const attributes: string[] = [];
  const dataEntries: string[] = [];

  const itemName = getAttr(node, "wx:for-item") || "item";
  const indexName = getAttr(node, "wx:for-index") || "index";
  const keyName = getAttr(node, "wx:key");
  const localScoped = forExpr ? [...state.scoped, itemName, indexName] : state.scoped;

  if (forExpr) {
    collectIdentifiers(forExpr, state.identifiers);
    directives.push(`v-for="(${itemName}, ${indexName}) in ${forExpr}"`);
    if (keyName === "*this") {
      directives.push(`:key="${itemName}"`);
    } else if (keyName === "index") {
      directives.push(`:key="${indexName}"`);
    } else if (keyName) {
      directives.push(`:key="${itemName}.${keyName}"`);
    } else {
      directives.push(`:key="${indexName}"`);
    }
  }

  if (ifRaw) {
    const expr = pureExpression(ifRaw) || "false";
    collectIdentifiers(expr, state.identifiers);
    directives.push(`v-if="${escapeAttr(expr)}"`);
  } else if (elifRaw) {
    const expr = pureExpression(elifRaw) || "false";
    collectIdentifiers(expr, state.identifiers);
    directives.push(`v-else-if="${escapeAttr(expr)}"`);
  } else if (elseAttr) {
    directives.push("v-else");
  }

  for (const attr of node.attrs) {
    const name = attr.name;
    if (
      name === "wx:for" ||
      name === "wx:for-item" ||
      name === "wx:for-index" ||
      name === "wx:key" ||
      name === "wx:if" ||
      name === "wx:elif" ||
      name === "wx:else" ||
      name === "hover-stop-propagation" ||
      name === "hover-start-time" ||
      name === "hover-stay-time" ||
      name === "placeholder-class" ||
      name === "show-menu-by-longpress" ||
      name === "scroll-with-animation" ||
      name === "scroll-anchoring" ||
      name === "enable-flex" ||
      name === "adjust-position" ||
      name === "cursor-spacing" ||
      name === "confirm-hold" ||
      name === "cursor" ||
      name === "selection-start" ||
      name === "selection-end"
    ) {
      continue;
    }

    if (name === "class") {
      if (hasInterpolation(attr.value)) {
        const expr = mixedExpression(attr.value);
        collectIdentifiers(expr, state.identifiers);
        attributes.push(`:class="${escapeAttr(expr)}"`);
      } else {
        attributes.push(`class="${escapeAttr(attr.value)}"`);
      }
      continue;
    }

    if (name === "style") {
      if (hasInterpolation(attr.value)) {
        const expr = mixedExpression(attr.value);
        collectIdentifiers(expr, state.identifiers);
        attributes.push(`:style="${escapeAttr(expr)}"`);
      } else {
        attributes.push(`style="${escapeAttr(attr.value)}"`);
      }
      continue;
    }

    if (name === "hidden") {
      const expr = toExpression(attr.value || "true");
      collectIdentifiers(expr, state.identifiers);
      directives.push(`v-show="!(${escapeAttr(expr)})"`);
      continue;
    }

    if (name === "hover-class") {
      if (attr.value === "none") continue;
      const expr = toExpression(attr.value);
      if (hasInterpolation(attr.value)) {
        collectIdentifiers(expr, state.identifiers);
        attributes.push(`:data-hover-class="${escapeAttr(expr)}"`);
      } else {
        attributes.push(`data-hover-class="${escapeAttr(attr.value)}"`);
      }
      continue;
    }

    if (name.startsWith("bind") || name.startsWith("catch")) {
      const isCatch = name.startsWith("catch");
      const event = name.slice(isCatch ? 5 : 4);
      const method = attr.value.trim();
      if (!method) continue;
      const stop = isCatch ? ".stop" : "";
      if (event === "tap") {
        directives.push(`@click${stop}="wxEvt('${method}', $event)"`);
      } else if (
        event === "touchstart" ||
        event === "touchmove" ||
        event === "touchend"
      ) {
        directives.push(`@${event}${stop}="wxEvt('${method}', $event)"`);
      } else if (event === "input") {
        directives.push(`@input${stop}="wxInput('${method}', $event)"`);
      } else if (event === "change") {
        directives.push(`@change${stop}="wxChange('${method}', $event)"`);
      } else if (event === "focus") {
        directives.push(`@focus="wxFocus('${method}', $event)"`);
      } else if (event === "blur") {
        directives.push(`@blur="wxBlur('${method}', $event)"`);
      } else if (event === "confirm") {
        directives.push(`@keyup.enter="wxConfirm('${method}', $event)"`);
      } else if (event === "longpress") {
        directives.push(
          `@pointerdown="wxLongStart('${method}', $event)"`,
          '@pointermove="wxLongMove($event)"',
          '@pointerup="wxLongEnd($event)"',
          '@pointerleave="wxLongEnd($event)"',
          '@pointercancel="wxLongEnd($event)"'
        );
      } else if (event === "error") {
        directives.push(`@error${stop}="wxEvt('${method}', $event)"`);
      }
      continue;
    }

    if (name.startsWith("data-")) {
      const key = camelKey(name);
      const expr = toExpression(attr.value);
      if (hasInterpolation(attr.value)) {
        collectIdentifiers(expr, state.identifiers);
        attributes.push(`:${name}="${escapeAttr(expr)}"`);
      } else {
        attributes.push(`${name}="${escapeAttr(attr.value)}"`);
      }
      dataEntries.push(`${key}: (${expr})`);
      continue;
    }

    if (name === "id") {
      if (hasInterpolation(attr.value)) {
        const expr = mixedExpression(attr.value);
        collectIdentifiers(expr, state.identifiers);
        attributes.push(`:id="${escapeAttr(expr)}"`);
      } else {
        attributes.push(`id="${escapeAttr(attr.value)}"`);
      }
      continue;
    }

    if (name === "disabled" || name === "checked") {
      const expr = attr.hasValue ? toExpression(attr.value) : "true";
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`:${name}="${escapeAttr(expr)}"`);
      continue;
    }

    if (name === "scroll-y" || name === "scroll-x") {
      const prop = name === "scroll-y" ? "scroll-y" : "scroll-x";
      const expr = attr.hasValue ? toExpression(attr.value) : "true";
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`:${prop}="${escapeAttr(expr)}"`);
      continue;
    }

    if (name === "scroll-into-view") {
      const expr = toExpression(attr.value);
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`:scroll-into-view="${escapeAttr(expr)}"`);
      continue;
    }

    if (name === "nodes" || name === "src" || name === "range" || name === "value") {
      const expr = toExpression(attr.value);
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`:${name}="${escapeAttr(expr)}"`);
      continue;
    }

    if (name === "mode" && mappedTag === "img") {
      const expr = toExpression(attr.value);
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`:data-mode="${escapeAttr(expr)}"`);
      continue;
    }

    if (name === "color") {
      const expr = toExpression(attr.value);
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`:color="${escapeAttr(expr)}"`);
      continue;
    }

    if (name === "confirm-type") {
      const map: Record<string, string> = {
        send: "send",
        search: "search",
        next: "next",
        go: "go",
        done: "done",
      };
      attributes.push(`enterkeyhint="${map[attr.value] || "done"}"`);
      continue;
    }

    if (name === "type" && mappedTag === "input") {
      const type = attr.value === "digit" ? "number" : attr.value;
      attributes.push(`type="${escapeAttr(type || "text")}"`);
      if (type === "number" || type === "digit") {
        attributes.push('inputmode="decimal"');
      }
      continue;
    }

    if (name === "focus" && (mappedTag === "input" || mappedTag === "textarea")) {
      const expr = attr.hasValue ? toExpression(attr.value) : "true";
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`v-wx-focus="${escapeAttr(expr)}"`);
      continue;
    }

    if (name === "password") {
      attributes.push('type="password"');
      continue;
    }

    if (name === "loading" || name === "focus" || name === "plain" || name === "form-type" || name === "open-type") {
      continue;
    }

    if (!attr.hasValue) {
      if (mappedTag === "input" || mappedTag === "textarea") continue;
      attributes.push(name);
      continue;
    }

    if (hasInterpolation(attr.value)) {
      const expr = toExpression(attr.value);
      collectIdentifiers(expr, state.identifiers);
      attributes.push(`:${name}="${escapeAttr(expr)}"`);
    } else {
      attributes.push(`${name}="${escapeAttr(attr.value)}"`);
    }
  }

  if (dataEntries.length > 0) {
    directives.push(
      `v-wx-dataset="${escapeAttr(`{ ${dataEntries.join(", ")} }`)}"`
    );
  }

  const childState: RenderState = {
    ...state,
    scoped: localScoped,
  };
  const inner = renderChildren(node.children, childState);

  if (forExpr) {
    // Vue 3 中 v-if 优先级高于 v-for，同时出现时把 v-if 放到内层。
    const movedIf = directives.find((item) => item.startsWith("v-if="));
    if (movedIf && ifRaw) {
      const rest = directives.filter((item) => item !== movedIf);
      const innerAttr = [...rest.filter((item) => !item.startsWith("v-for=") && !item.startsWith(":key=")), movedIf]
        .concat(attributes, dataEntries.length ? [] : [])
        .join(" ");
      const tagOpen = isTemplate
        ? `<template ${innerAttr}>${inner}</template>`
        : `<${mappedTag} ${innerAttr}>${inner || (VOID_TAGS.has(node.tag) ? "" : "")}${
            VOID_TAGS.has(node.tag) ? "" : `</${mappedTag}>`
          }`;
      const forAttr = rest.filter((item) => item.startsWith("v-for=") || item.startsWith(":key=")).join(" ");
      return `<template ${forAttr}>${tagOpen}</template>`;
    }
    return isTemplate
      ? `<template ${directives.concat(attributes).join(" ")}>${inner}</template>`
      : `<${mappedTag} ${directives.concat(attributes).join(" ")}>${
          VOID_TAGS.has(node.tag) ? "" : inner
        }${VOID_TAGS.has(node.tag) ? "" : `</${mappedTag}>`}`;
  }

  const allAttrs = directives.concat(attributes).join(" ");
  if (isTemplate) {
    return `<template ${allAttrs}>${inner}</template>`;
  }
  if (VOID_TAGS.has(node.tag)) {
    return `<${mappedTag} ${allAttrs} />`;
  }
  return `<${mappedTag} ${allAttrs}>${inner}</${mappedTag}>`;
}

export interface CompiledWxml {
  template: string;
  identifiers: string[];
}

export function compileWxml(source: string): CompiledWxml {
  const nodes = parseWxml(source);
  const state: RenderState = { identifiers: new Set(), scoped: [] };
  const template = renderChildren(nodes, state);
  return {
    template,
    identifiers: Array.from(state.identifiers),
  };
}
