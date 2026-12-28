// 저녁 폰 알림. 푸시에는 내용이 없고 문구는 여기 고정돼 있다(잠금 화면에 건강 정보가 보이지 않게).
// 범위(scope)가 /c/<토큰>이라 누르면 내 기록 화면이 열린다.
self.addEventListener("push", (e) => {
  e.waitUntil(self.registration.showNotification("Watchme", {
    body: "오늘 하루 어땠어요? 10초면 기록돼요.",
    icon: "/static/icons/icon-192.png",
    tag: "evening",
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil((async () => {
    const home = self.registration.scope;
    const open = (await self.clients.matchAll({ type: "window", includeUncontrolled: true })).find((c) => c.url === home);
    return open ? open.focus() : self.clients.openWindow(home);
  })());
});
