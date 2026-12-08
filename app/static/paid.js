if (new URLSearchParams(location.search).get("cancelled")) {
  document.getElementById("t").textContent = "Payment cancelled";
  document.getElementById("m").textContent = "No money was taken. You can use the link again whenever you are ready.";
}
