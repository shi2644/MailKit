<template>
  <view class="tabbar" :class="{ 'tabbar--hidden': tabBarState.hidden }">
    <view
      v-for="(item, index) in items"
      :key="item.pagePath"
      class="tabbar__item"
      :class="{ 'tabbar__item--active': tabBarState.selected === index }"
      data-hover-class="tabbar__item--active"
      @click="onTap(item, index)"
    >
      <view class="tabbar__icon" :class="`tabbar__icon--${item.icon}`"></view>
      <view class="tabbar__label">{{ item.text }}</view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { tabBarState } from "@/runtime/tabbar";
import { navigateTo, switchTab } from "@/runtime/nav";

const items = [
  { pagePath: "/pages/inbox/index", text: "收件箱", icon: "inbox" },
  { pagePath: "/pages/schedule/index", text: "日程", icon: "calendar" },
  { pagePath: "/pages/chat/index", text: "助手", icon: "assistant", navigate: true },
  { pagePath: "/pages/me/index", text: "我的", icon: "me" },
];

function onTap(item: (typeof items)[number], index: number) {
  if (tabBarState.selected === index) return;
  if (item.navigate) {
    navigateTo(item.pagePath);
    return;
  }
  switchTab(item.pagePath);
}
</script>
