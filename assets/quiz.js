/* Reusable interactive quiz feedback engine for /teach lessons */
(function () {
  function initQuizzes() {
    const cards = Array.from(document.querySelectorAll(".quiz-card"));
    const summaryEl = document.querySelector(".quiz-summary");
    if (!cards.length) return;

    let answered = 0;
    let correctCount = 0;

    function updateSummary() {
      if (!summaryEl) return;
      summaryEl.textContent =
        "Progress: " +
        answered +
        "/" +
        cards.length +
        " answered (" +
        correctCount +
        " correct).";
    }

    cards.forEach((card) => {
      const answerIndex = Number(card.getAttribute("data-answer"));
      const explainOk = card.getAttribute("data-explain-ok") || "Correct.";
      const explainBad = card.getAttribute("data-explain-bad") || "Not quite.";
      const options = Array.from(card.querySelectorAll(".quiz-option"));
      const feedback = card.querySelector(".quiz-feedback");
      let done = false;

      options.forEach((btn, idx) => {
        btn.addEventListener("click", () => {
          if (done) return;
          done = true;
          answered += 1;

          const isCorrect = idx === answerIndex;
          if (isCorrect) {
            correctCount += 1;
            btn.classList.add("is-correct");
          } else {
            btn.classList.add("is-wrong");
            if (options[answerIndex]) {
              options[answerIndex].classList.add("is-correct");
            }
          }

          options.forEach((b) => {
            b.disabled = true;
          });

          if (feedback) {
            feedback.textContent = isCorrect ? explainOk : explainBad;
            feedback.classList.add("visible", isCorrect ? "ok" : "bad");
          }

          updateSummary();
        });
      });
    });

    updateSummary();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initQuizzes);
  } else {
    initQuizzes();
  }
})();
