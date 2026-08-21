<?php
/**
 * OddsSmart — database connection.
 *
 * One PDO handle per request, shared through db(). Every query in the
 * codebase goes through a prepared statement (spec section 7); emulation
 * is switched OFF so placeholders are sent to MySQL rather than being
 * interpolated by the driver.
 */
declare(strict_types=1);

if (!defined('ODDSSMART')) {
    http_response_code(403);
    exit('Direct access denied.');
}

function db(): PDO
{
    static $pdo = null;
    if ($pdo instanceof PDO) {
        return $pdo;
    }

    $dsn = sprintf(
        'mysql:host=%s;port=%s;dbname=%s;charset=utf8mb4',
        env('DB_HOST', 'localhost'),
        env('DB_PORT', '3306'),
        env('DB_NAME', '')
    );

    try {
        $pdo = new PDO($dsn, env('DB_USER', ''), env('DB_PASS', ''), [
            PDO::ATTR_ERRMODE            => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
            // Real prepared statements, not driver-side string building.
            PDO::ATTR_EMULATE_PREPARES   => false,
            PDO::ATTR_STRINGIFY_FETCHES  => false,
        ]);
    } catch (PDOException $e) {
        error_log('OddsSmart DB connection failed: ' . $e->getMessage());
        http_response_code(503);
        if (IS_DEV) {
            exit('Database connection failed: ' . htmlspecialchars($e->getMessage(), ENT_QUOTES));
        }
        exit('Service temporarily unavailable. Please try again shortly.');
    }

    // Keep MySQL's session clock on UTC so NOW() lines up with the poller.
    $pdo->exec("SET time_zone = '+00:00'");

    return $pdo;
}

/** Run a prepared statement and hand back the statement handle. */
function db_query(string $sql, array $params = []): PDOStatement
{
    $stmt = db()->prepare($sql);
    $stmt->execute($params);
    return $stmt;
}

/** Fetch a single row, or null. */
function db_one(string $sql, array $params = []): ?array
{
    $row = db_query($sql, $params)->fetch();
    return $row === false ? null : $row;
}

/** Fetch every matching row. */
function db_all(string $sql, array $params = []): array
{
    return db_query($sql, $params)->fetchAll();
}

/** Fetch the first column of the first row, or null. */
function db_value(string $sql, array $params = []): mixed
{
    $value = db_query($sql, $params)->fetchColumn();
    return $value === false ? null : $value;
}
