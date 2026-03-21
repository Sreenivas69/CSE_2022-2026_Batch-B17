function startTimer(minutes, onExpire) {
  let remaining = minutes * 60;
  const el = document.getElementById("timer");
  const tick = () => {
    const m = Math.floor(remaining / 60);
    const s = remaining % 60;
    if (el) el.textContent = `${m}:${s.toString().padStart(2, "0")}`;
    remaining -= 1;
    if (remaining < 0) {
      onExpire();
      clearInterval(interval);
    }
  };
  tick();
  const interval = setInterval(tick, 1000);
}

function startTimerFromRemaining(remainingSeconds, onExpire) {
  let remaining = remainingSeconds;
  const el = document.getElementById("timer");
  const overlayTimerEl = document.getElementById("overlayTimer");
  const tick = () => {
    const m = Math.floor(remaining / 60);
    const s = remaining % 60;
    const timeString = `${m}:${s.toString().padStart(2, "0")}`;
    if (el) el.textContent = timeString;
    // Update overlay timer if it exists
    if (overlayTimerEl) {
      overlayTimerEl.textContent = timeString;
      // Change color based on remaining time
      if (remaining < 60) {
        overlayTimerEl.style.color = '#f44336'; // Red when less than 1 minute
      } else if (remaining < 300) {
        overlayTimerEl.style.color = '#ff9800'; // Orange when less than 5 minutes
      } else {
        overlayTimerEl.style.color = '#fff'; // White otherwise
      }
    }
    remaining -= 1;
    if (remaining < 0) {
      onExpire();
      clearInterval(interval);
    }
  };
  tick();
  const interval = setInterval(tick, 1000);
}




