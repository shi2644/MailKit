<template>
  <div class="wx-rich-text" v-html="cleanHtml"></div>
</template>

<script setup lang="ts">
import DOMPurify from "dompurify";
import { computed } from "vue";

const props = defineProps<{
  nodes?: string | Array<unknown>;
}>();

let configured = false;

function configure() {
  if (configured) return;
  configured = true;
  DOMPurify.addHook("afterSanitizeAttributes", (node) => {
    if (node.tagName === "A") {
      node.setAttribute("target", "_blank");
      node.setAttribute("rel", "noopener noreferrer");
    }
  });
}

const cleanHtml = computed(() => {
  configure();
  const raw =
    typeof props.nodes === "string"
      ? props.nodes
      : Array.isArray(props.nodes)
        ? props.nodes
            .map((item) =>
              typeof item === "string" ? item : (item as { text?: string })?.text || ""
            )
            .join("")
        : "";
  return DOMPurify.sanitize(raw, {
    FORBID_TAGS: [
      "script",
      "style",
      "head",
      "html",
      "body",
      "link",
      "meta",
      "iframe",
      "object",
      "embed",
      "form",
      "input",
      "button",
      "video",
      "audio",
    ],
    FORBID_ATTR: ["onerror", "onload", "onclick"],
  });
});
</script>
