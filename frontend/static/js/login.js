/* AquaWatch sign-in page behaviour. */
(function () {
  "use strict";

  var TOKEN_KEY = "aquawatch_token";
  var USER_KEY = "aquawatch_user";

  var form = document.getElementById("loginForm");
  if (!form) return;

  var usernameInput = document.getElementById("username");
  var passwordInput = document.getElementById("password");
  var submitButton = document.getElementById("loginSubmit");
  var errorBox = document.getElementById("loginError");
  var hintBox = document.getElementById("loginHint");
  var toggleButton = document.getElementById("togglePassword");

  // Already authenticated sessions go straight to the dashboard.
  if (localStorage.getItem(TOKEN_KEY)) {
    window.location.replace("/");
    return;
  }

  function showError(message) {
    errorBox.textContent = message || "Unable to sign in. Please try again.";
    errorBox.hidden = false;
    hintBox.hidden = true;
  }

  function clearMessages() {
    errorBox.textContent = "";
    errorBox.hidden = true;
    hintBox.textContent = "";
    hintBox.hidden = true;
  }

  function setLoading(isLoading) {
    submitButton.disabled = isLoading;
    submitButton.classList.toggle("is-loading", isLoading);
    submitButton.setAttribute("aria-busy", isLoading ? "true" : "false");
    var label = submitButton.querySelector(".btn__label");
    if (label) label.textContent = isLoading ? "Signing in…" : "Sign in";
    usernameInput.disabled = isLoading;
    passwordInput.disabled = isLoading;
  }

  async function readError(response) {
    var fallback = "Sign in failed (" + response.status + ").";
    try {
      var data = await response.json();
      if (data && data.detail) {
        return typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch (ignored) {
      /* Response was not JSON; keep the fallback message. */
    }
    return fallback;
  }

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    clearMessages();

    var username = usernameInput.value.trim();
    var password = passwordInput.value;

    if (!username || !password) {
      showError("Enter both your username and password.");
      (!username ? usernameInput : passwordInput).focus();
      return;
    }

    setLoading(true);
    try {
      var response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username, password: password })
      });

      if (!response.ok) {
        if (response.status === 401) {
          showError("Invalid username or password.");
        } else if (response.status === 403) {
          showError("This account is inactive. Contact your administrator.");
        } else {
          showError(await readError(response));
        }
        passwordInput.focus();
        return;
      }

      var data = await response.json();
      if (!data || !data.access_token) {
        showError("The server did not return an access token.");
        return;
      }

      localStorage.setItem(TOKEN_KEY, data.access_token);
      localStorage.setItem(USER_KEY, JSON.stringify(data.user || {}));
      window.location.replace("/");
    } catch (error) {
      showError("Cannot reach the server. Check your connection and try again.");
    } finally {
      setLoading(false);
    }
  });

  document.querySelectorAll(".demo-account").forEach(function (button) {
    button.addEventListener("click", function () {
      usernameInput.value = button.dataset.username || "";
      passwordInput.value = button.dataset.password || "";
      clearMessages();
      hintBox.textContent = "Demo credentials filled. Choose Sign in to continue.";
      hintBox.hidden = false;
      passwordInput.focus();
    });
  });

  if (toggleButton) {
    toggleButton.addEventListener("click", function () {
      var show = passwordInput.type === "password";
      passwordInput.type = show ? "text" : "password";
      toggleButton.textContent = show ? "Hide" : "Show";
      toggleButton.setAttribute("aria-label", show ? "Hide password" : "Show password");
      toggleButton.setAttribute("aria-pressed", show ? "true" : "false");
      passwordInput.focus();
    });
  }

  usernameInput.addEventListener("input", clearMessages);
  passwordInput.addEventListener("input", clearMessages);
})();
