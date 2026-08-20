<?php
/**
 * OddsHawk — alert feed and tier gating.
 *
 * The single source of truth for "which alerts may this user see". Both
 * the server-rendered dashboard and the polling endpoint read the feed
 * through here, so the two can never disagree about what a tier is
 * entitled to (spec sections 6 and 8).
 */
declare(strict_types=1);

if (!defined('ODDSHAWK')) {
    http_response_code(403);
    exit('Direct access denied.');
}

/** Newest alerts a paid tier will be handed in one response. */
const ALERT_FEED_LIMIT = 50;

/**
 * What each tier gets.
 *
 *   limit          how many alerts come back
 *   delay_minutes  alerts younger than this are withheld
 *   sees           which alerts.tier_required values are visible
 *
 * A note on the free tier: it is shown every kind of alert, just ten
 * minutes late. That is deliberate — the delayed feed is the shop window
 * (spec section 8 calls the free tier a marketing funnel), so filtering
 * it by tier_required as well would leave it almost empty and there would
 * be nothing to upgrade for. The delay is the gate, not the alert type.
 */
function tier_rules(string $tier): array
{
    return match ($tier) {
        'pro' => [
            'limit'         => ALERT_FEED_LIMIT,
            'delay_minutes' => 0,
            'sees'          => ['free', 'starter', 'pro'],
        ],
        'starter' => [
            'limit'         => ALERT_FEED_LIMIT,
            'delay_minutes' => 0,
            'sees'          => ['free', 'starter'],
        ],
        default => [   // free, and anything unrecognised
            'limit'         => 3,
            'delay_minutes' => 10,
            'sees'          => ['free', 'starter', 'pro'],
        ],
    };
}

/**
 * The alerts this user may see, newest first.
 *
 * `is_new` marks an alert the user has not been shown before, tracked in
 * user_alert_views. Pass $sport to scope the feed to one sport; the
 * default of null returns every sport, so adding cricket later needs no
 * change here.
 */
function fetch_alerts_for_user(int $userId, string $tier, ?string $sport = null): array
{
    $rules = tier_rules($tier);

    $seesPlaceholders = implode(',', array_fill(0, count($rules['sees']), '?'));

    $sql = "SELECT a.id, a.sport, a.match_id, a.alert_type,
                   a.home_team, a.away_team, a.league, a.minute, a.score,
                   a.trigger_detail, a.odds_before, a.odds_after,
                   a.tier_required,
                   DATE_FORMAT(a.fired_at, '%Y-%m-%dT%H:%i:%sZ')      AS fired_at,
                   TIMESTAMPDIFF(SECOND, a.fired_at, UTC_TIMESTAMP()) AS age_seconds,
                   (v.alert_id IS NULL)                               AS is_new
              FROM alerts a
              LEFT JOIN user_alert_views v
                     ON v.alert_id = a.id AND v.user_id = ?
             WHERE a.tier_required IN ($seesPlaceholders)
               AND a.fired_at <= DATE_SUB(UTC_TIMESTAMP(), INTERVAL ? MINUTE)";

    $params = array_merge([$userId], $rules['sees'], [$rules['delay_minutes']]);

    if ($sport !== null) {
        $sql .= " AND a.sport = ?";
        $params[] = $sport;
    }

    $sql .= " ORDER BY a.fired_at DESC, a.id DESC LIMIT ?";

    // LIMIT is bound explicitly as an integer. With emulated prepares off,
    // MySQL 8 rejects a string-quoted LIMIT, so the default string binding
    // would break on Hostinger even though it works on MariaDB.
    $stmt = db()->prepare($sql);
    $position = 1;
    foreach ($params as $value) {
        $stmt->bindValue(
            $position++,
            $value,
            is_int($value) ? PDO::PARAM_INT : PDO::PARAM_STR
        );
    }
    $stmt->bindValue($position, $rules['limit'], PDO::PARAM_INT);
    $stmt->execute();

    $rows = $stmt->fetchAll();

    // Normalise types — JSON should carry numbers as numbers, and MySQL
    // hands back the computed columns as strings on some drivers.
    foreach ($rows as &$row) {
        $row['id']          = (int) $row['id'];
        $row['match_id']    = $row['match_id'] === null ? null : (int) $row['match_id'];
        $row['minute']      = $row['minute'] === null ? null : (int) $row['minute'];
        $row['age_seconds'] = (int) $row['age_seconds'];
        $row['is_new']      = (bool) $row['is_new'];
        $row['odds_before'] = $row['odds_before'] === null ? null : (float) $row['odds_before'];
        $row['odds_after']  = $row['odds_after']  === null ? null : (float) $row['odds_after'];
    }
    unset($row);

    return $rows;
}

/**
 * How many alerts the tier is holding back right now.
 *
 * Drives the upgrade prompt: telling a free user there are three alerts
 * they cannot see yet is the honest version of an upsell, because the
 * number is real.
 */
function hidden_alert_count(int $userId, string $tier, ?string $sport = null): int
{
    $rules = tier_rules($tier);
    if ($rules['delay_minutes'] === 0 && $rules['limit'] >= ALERT_FEED_LIMIT) {
        return 0;   // paid tiers are not withholding anything
    }

    $visible = count(fetch_alerts_for_user($userId, $tier, $sport));

    $sql    = 'SELECT COUNT(*) FROM alerts WHERE 1=1';
    $params = [];
    if ($sport !== null) {
        $sql     .= ' AND sport = ?';
        $params[] = $sport;
    }
    // Compare against what a pro user would be shown over the same window,
    // so the number means "alerts you are missing", not "alerts ever".
    $sql     .= ' AND fired_at >= DATE_SUB(UTC_TIMESTAMP(), INTERVAL ? HOUR)';
    $params[] = 24;

    $total = (int) db_value($sql, $params);

    return max(0, $total - $visible);
}

/**
 * Record that these alerts have been shown to the user, so the next
 * request can tell genuinely new ones from ones already seen.
 *
 * INSERT IGNORE against the (user_id, alert_id) primary key makes this
 * idempotent, so re-showing an alert is a no-op rather than an error.
 */
function mark_alerts_seen(int $userId, array $alertIds): void
{
    if ($alertIds === []) {
        return;
    }
    $values = implode(',', array_fill(0, count($alertIds), '(?, ?)'));

    $params = [];
    foreach ($alertIds as $alertId) {
        $params[] = $userId;
        $params[] = (int) $alertId;
    }
    db_query("INSERT IGNORE INTO user_alert_views (user_id, alert_id) VALUES $values", $params);
}

/** Human-readable "2 minutes ago". */
function relative_time(int $seconds): string
{
    if ($seconds < 60) {
        return 'just now';
    }
    $minutes = intdiv($seconds, 60);
    if ($minutes < 60) {
        return $minutes . ' min ago';
    }
    $hours = intdiv($minutes, 60);
    if ($hours < 24) {
        return $hours . ' hour' . ($hours === 1 ? '' : 's') . ' ago';
    }
    $days = intdiv($hours, 24);
    return $days . ' day' . ($days === 1 ? '' : 's') . ' ago';
}

/** Percentage drift between two prices, e.g. "+53%". */
function odds_delta(?float $before, ?float $after): ?string
{
    if ($before === null || $after === null || $before <= 0.0) {
        return null;
    }
    $pct = (int) round((($after - $before) / $before) * 100);
    return ($pct > 0 ? '+' : '') . $pct . '%';
}
