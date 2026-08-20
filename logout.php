<?php
/**
 * Logout — destroy the session and return to the login screen.
 */
declare(strict_types=1);

require_once __DIR__ . '/includes/config.php';
require_once __DIR__ . '/includes/db.php';
require_once __DIR__ . '/includes/session.php';

destroy_session();
redirect('/login.php?loggedout=1');
