/**
 * 自定义底部 Tab 栏。
 *
 * 与展示稿一致：悬浮白色胶囊容器，选中项为深绿胶囊。
 * 各 Tab 页面在 onShow 中调用 getTabBar().setData({ selected }) 同步选中态。
 */

Component({
  data: {
    selected: 0,
    hidden: false,
    list: [
      { pagePath: "/pages/inbox/index", text: "收件箱", icon: "inbox", navigate: false },
      { pagePath: "/pages/schedule/index", text: "日程", icon: "calendar", navigate: false },
      {
        pagePath: "/pages/chat/index",
        text: "助手",
        icon: "assistant",
        navigate: true,
      },
      { pagePath: "/pages/me/index", text: "我的", icon: "me", navigate: false },
    ],
  },

  methods: {
    onTabTap(event: { currentTarget: { dataset: { index: number } } }) {
      const index = event.currentTarget.dataset.index;
      if (index === this.data.selected) {
        return;
      }
      const target = this.data.list[index];
      if (target.navigate) {
        // 助手页是普通页面：保留原生右滑返回，同时不显示底部导航。
        wx.navigateTo({ url: target.pagePath });
        return;
      }
      wx.switchTab({ url: target.pagePath });
    },
  },
});
