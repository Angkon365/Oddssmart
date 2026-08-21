<?php
/**
 * OddsSmart — what each subscription tier is and what it gets.
 *
 * Everything tier-related lives here: the names and prices shown to
 * users, the ranking used for comparisons, and the feed policy the
 * dashboard and the alerts endpoint enforce (spec section 8).
 *
 * Keeping it in one file means the pricing table, the upgrade page, the
 * dashboard banner and the API can never quote different rules.
 */
declare(strict_types=1);

if (!defined('ODDSSMART')) {
    http_response_code(403);
    exit('Direct access denied.');
}

/** Newest alerts a paid tier is handed in one response. */
const ALERT_FEED_LIMIT = 50;

/** Lowest to highest. Position in this list is the tier's rank. */
const TIER_ORDER = ['free', 'starter', 'pro'];

/** Presentation details, straight from spec section 8. */
const TIER_META = [
    'free' => [
        'label'    => 'Free',
        'price'    => 0,
        'blurb'    => 'Telegram group plus a delayed sample of the dashboard.',
        'features' => [
            'Telegram group access',
            'Dashboard: last 3 alerts',
            '10-minute delay',
        ],
        'missing'  => ['No real-time alerts'],
    ],
    'starter' => [
        'label'    => 'Starter',
        'price'    => 25,
        'blurb'    => 'The live feed, the moment each alert fires.',
        'features' => [
            'Real-time dashboard alerts',
            'Full alert history',
            'Football coverage',
            'Email alerts',
        ],
        'missing'  => [],
    ],
    'pro' => [
        'label'    => 'Pro',
        'price'    => 59,
        'blurb'    => 'Everything in Starter, first in the queue.',
        'features' => [
            'Everything in Starter',
            'Priority delivery',
            'Advanced filters',
            'Cricket when it lands',
        ],
        'missing'  => [],
    ],
];

/** Is this a tier we recognise? */
function tier_exists(string $tier): bool
{
    return in_array($tier, TIER_ORDER, true);
}

/** Rank of a tier; unknown tiers rank as free. */
function tier_rank(string $tier): int
{
    $rank = array_search($tier, TIER_ORDER, true);
    return $rank === false ? 0 : (int) $rank;
}

/** Does $tier reach at least $required? */
function tier_at_least(string $tier, string $required): bool
{
    return tier_rank($tier) >= tier_rank($required);
}

/** Display name, e.g. "Starter". */
function tier_label(string $tier): string
{
    return TIER_META[$tier]['label'] ?? ucfirst($tier);
}

/** Monthly price in whole dollars. */
function tier_price(string $tier): int
{
    return (int) (TIER_META[$tier]['price'] ?? 0);
}

/** Is this a paying tier? */
function tier_is_paid(string $tier): bool
{
    return tier_price($tier) > 0;
}

/**
 * What the feed hands this tier.
 *
 *   limit          how many alerts come back
 *   delay_minutes  alerts younger than this are withheld
 *   sees           which alerts.tier_required values are visible
 *
 * On the free tier: it is shown every kind of alert, just ten minutes
 * late. Filtering it by tier_required as well would leave it nearly
 * empty, and section 8 casts the free tier as the marketing funnel — so
 * the delay is the gate, not the alert type.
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

/** True when the tier only gets the delayed sample. */
function tier_is_delayed(string $tier): bool
{
    return tier_rules($tier)['delay_minutes'] > 0;
}
