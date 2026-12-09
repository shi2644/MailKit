import { reactive } from "vue";

export const tabBarState = reactive({
  selected: 0,
  hidden: false,
});

export function getTabBar() {
  return {
    data: tabBarState,
    setData(patch: Record<string, unknown>) {
      Object.assign(tabBarState, patch);
    },
  };
}

export const TAB_ROUTES = [
  "/pages/inbox/index",
  "/pages/schedule/index",
  "/pages/me/index",
];
