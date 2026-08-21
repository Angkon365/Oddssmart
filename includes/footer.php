<?php
if (!defined('ODDSSMART')) {
    http_response_code(403);
    exit('Direct access denied.');
}
?>
</main>
<footer class="site-footer">
  <div class="wrap">
    <p>&copy; <?= date('Y') ?> <?= e(APP_NAME) ?>. Football red-card odds-drop alerts.</p>
    <p class="fine-print">
      18+. Betting involves risk — never stake more than you can afford to lose.
      OddsSmart provides information only, not betting advice.
    </p>
  </div>
</footer>
</body>
</html>
