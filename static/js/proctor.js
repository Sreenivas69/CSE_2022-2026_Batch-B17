function sendEvent(testId, type) {
  fetch("/proctor/event", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ test_id: testId, event_type: type }),
  })
    .then((r) => r.json())
    .then((res) => {
      if (res.action === "WARN") {
        showWarning(`Warning: ${type === "TAB_SWITCH" ? "Tab switch detected" : "Policy violation detected"}. You have ${res.warnings_used || 0} warning(s).`);
      }
      if (res.action === "TERMINATE") {
        alert("Test terminated due to policy violation.");
        // Find and submit the assessment form
        const form = document.querySelector('form[method="post"]');
        if (form) {
          form.submit();
        } else {
          // If form not found, try to terminate via API
          fetch(`/assessment/terminate/${testId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ reason: "Policy violation" })
          }).then(() => {
            window.location.href = "/employee/dashboard";
          });
        }
      }
    })
    .catch((err) => {
      console.error("Error sending proctoring event:", err);
    });
}

function showWarning(message) {
  // Show warning banner if it exists
  const warningBanner = document.getElementById('warningBanner');
  const warningText = document.getElementById('warningText');
  if (warningBanner && warningText) {
    warningText.textContent = message;
    warningBanner.style.display = 'block';
    // Auto-hide after 5 seconds
    setTimeout(() => {
      if (warningBanner) {
        warningBanner.style.display = 'none';
      }
    }, 5000);
  } else {
    alert(message);
  }
}

function setupProctoring(testId) {
  // Tab switching detection
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      sendEvent(testId, "TAB_SWITCH");
    }
  });
  
  window.addEventListener("blur", () => {
    sendEvent(testId, "TAB_SWITCH");
  });
  
  // Prevent common keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    // Prevent F12 (Developer Tools), Ctrl+Shift+I, Ctrl+Shift+J, Ctrl+U
    if (e.key === "F12" || 
        (e.ctrlKey && e.shiftKey && (e.key === "I" || e.key === "J")) ||
        (e.ctrlKey && e.key === "u")) {
      e.preventDefault();
      sendEvent(testId, "TAB_SWITCH");
      return false;
    }
  });
}




