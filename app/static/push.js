// 저녁 폰 알림 켜기·끄기. JS가 없거나 서버 키가 없으면 상자가 보이지 않고 나머지 화면은 그대로다.
(() => {
  const box = document.querySelector(".push");
  if (!box) return;
  const { key, token, time } = box.dataset;
  const scope = `/c/${token}`;

  const show = (text, ...buttons) => {
    box.replaceChildren(...(text ? [Object.assign(document.createElement("p"), { textContent: text })] : []), ...buttons);
    box.hidden = false;
  };
  const button = (label, cls, onclick) =>
    Object.assign(document.createElement("button"), { type: "button", className: cls, textContent: label, onclick });
  const post = async (path, endpoint) => {
    const r = await fetch(`${scope}/${path}`, { method: "POST", body: new URLSearchParams({ endpoint }) });
    if (!r.ok) throw new Error(r.status);
  };

  const copyUrl = async () => {
    const url = location.origin + scope;
    try {
      await navigator.clipboard.writeText(url);
      show("주소를 복사했어요. 크롬(아이폰은 사파리)에 붙여 넣어 열어 주세요.");
    } catch {
      prompt("이 주소를 복사해 주세요", url); // 카톡 안 브라우저는 클립보드를 막기도 한다
    }
  };
  const otherBrowser = () =>
    show("크롬(아이폰은 사파리)에서 열면 저녁 알림을 받을 수 있어요.", button("주소 복사", "linkish", copyUrl));
  const denied = () => show("알림이 꺼져 있어요. 폰 설정에서 Watchme 알림을 켜 주세요.");
  const ask = (text, onclick) => show(text, button(`${time}에 알려 주세요 🔔`, "btn btn-sm", onclick));
  const addToHome = () =>
    show("아이폰은 홈 화면에 추가해야 알림이 와요. ① 공유 버튼 ② '홈 화면에 추가' ③ 새로 생긴 아이콘으로 열고 이 버튼을 다시 눌러 주세요.");
  const on = (sub) => show(`🔔 ${time} 알림 켜짐`, button("끄기", "linkish", () => turnOff(sub)));

  async function turnOn(e) {
    e.target.disabled = true;
    let sub;
    try {
      // 아이폰은 누른 직후에만 권한을 물을 수 있어서 가장 먼저 부른다
      if (await Notification.requestPermission() !== "granted") return Notification.permission === "denied" ? denied() : ask("", turnOn);
      await navigator.serviceWorker.register("/sw.js", { scope });
      const reg = await navigator.serviceWorker.ready;
      const raw = atob(key.replace(/-/g, "+").replace(/_/g, "/"));
      sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, (c) => c.charCodeAt(0)) });
      await post("push", sub.endpoint);
      on(sub);
    } catch {
      await sub?.unsubscribe().catch(() => {}); // 서버가 모르는 구독이 '켜짐'으로 보이지 않게
      ask("알림을 켜지 못했어요. 잠시 후 다시 눌러 주세요.", turnOn);
    }
  }

  async function turnOff(sub) {
    try {
      await post("push/off", sub.endpoint);
      await sub.unsubscribe();
      ask("", turnOn);
    } catch {
      show("끄지 못했어요. 잠시 후 다시 눌러 주세요.", button("끄기", "linkish", () => turnOff(sub)));
    }
  }

  (async () => {
    const supported = "PushManager" in window && "serviceWorker" in navigator && "Notification" in window;
    if (/KAKAOTALK/i.test(navigator.userAgent) && !supported) return otherBrowser();
    if (navigator.standalone === false) return ask("", addToHome); // 아이폰·아이패드 브라우저 (홈 화면 앱이면 true)
    if (!supported) return otherBrowser();
    if (Notification.permission === "denied") return denied();
    const reg = await navigator.serviceWorker.getRegistration(scope);
    const sub = await reg?.pushManager.getSubscription();
    if (!sub) return ask("", turnOn);
    on(sub);
    post("push", sub.endpoint).catch(() => {}); // 서버 쪽 주소가 지워졌으면 다시 등록된다
  })();
})();
