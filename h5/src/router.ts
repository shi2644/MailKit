import { createRouter, createWebHistory } from "vue-router";
import { buildPageComponents } from "./pages";
import QrPage from "./components/QrPage.vue";
import AboutPage from "./components/AboutPage.vue";

const pages = buildPageComponents();

const routes = [
  {
    path: "/",
    name: "home",
    component: pages["/pages/welcome/index"],
  },
  {
    path: "/qr",
    name: "qr",
    component: QrPage,
  },
  {
    path: "/about",
    name: "about",
    component: AboutPage,
  },
  ...Object.entries(pages)
    .filter(([path]) => path !== "/pages/qrcode/index")
    .map(([path, component]) => ({
      path,
      component,
    })),
  {
    path: "/pages/qrcode/index",
    component: QrPage,
  },
  {
    path: "/:pathMatch(.*)*",
    redirect: "/",
  },
];

export const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior() {
    return { top: 0 };
  },
});
