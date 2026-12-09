<template>
  <router-view :key="$route.fullPath" />
  <TabBar v-if="showTab" />
  <ShareFab v-if="showShare" />
  <Overlays />
</template>

<script setup lang="ts">
import { computed, onMounted, watch } from "vue";
import { useRoute } from "vue-router";
import TabBar from "@/components/TabBar.vue";
import ShareFab from "@/components/ShareFab.vue";
import Overlays from "@/components/Overlays.vue";
import { tabBarState } from "@/runtime/tabbar";

const route = useRoute();

const TAB_INDEX: Record<string, number> = {
  "/pages/inbox/index": 0,
  "/pages/schedule/index": 1,
  "/pages/me/index": 3,
};

const showTab = computed(() => route.path in TAB_INDEX);
const showShare = computed(() =>
  ["/", "/pages/welcome/index"].includes(route.path)
);

watch(
  () => route.path,
  (path) => {
    if (path in TAB_INDEX) {
      tabBarState.selected = TAB_INDEX[path];
      tabBarState.hidden = false;
    } else {
      tabBarState.hidden = true;
    }
  },
  { immediate: true }
);

onMounted(() => {
  document.body.classList.add("is-h5");
});
</script>
