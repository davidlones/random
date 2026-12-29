const donate = document.getElementById("sol-donate");
donate.addEventListener("click", event => {
  if (!event.isTrusted || event.defaultPrevented ||
      location.origin !== "https://sol.system42.one") return;
  // Never delay or replace the anchor's default PayPal navigation.
  const message = {
    sender: "SOL37",
    message: "PayPal link opened. Payment unconfirmed.",
    severity: "info", duration: 10, ack: false
  };
  fetch("/unified-clock/esp/api/messages", {
    method: "POST", keepalive: true, credentials: "omit",
    referrerPolicy: "no-referrer", redirect: "error",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(message)
  }).catch(() => console.warn("ESP request could not be delivered"));
});