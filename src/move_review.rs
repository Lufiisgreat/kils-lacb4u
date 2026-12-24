use crate::{board_rules, stockfish::{SearchLine, Stockfish, MATE_SCORE}};
use anyhow::{ensure, Context, Result};
use std::sync::mpsc::{self, SyncSender};

pub struct MoveReview {
    pub id: u64,
    pub fen: String,
    pub played: String,
    pub depth: u32,
}

pub fn start(engine_path: String) -> SyncSender<MoveReview> {
    let (sender, receiver) = mpsc::sync_channel::<MoveReview>(4);
    std::thread::spawn(move || {
        let mut engine = match Stockfish::new_background(&engine_path) {
            Ok(engine) => engine,
            Err(error) => {
                eprintln!("Move review unavailable: {error:#}");
                return;
            }
        };
        for job in receiver {
            let rating = match rate(&mut engine, &job) {
                Ok(rating) => rating,
                Err(error) => {
                    eprintln!("Could not rate {}: {error:#}", job.played);
                    "Unrated"
                }
            };
            println!("Move rating: {} {rating}", job.id);
        }
    });
    sender
}

pub(crate) fn sound_sacrifice(fen: &str, score: i32, moves: &[String]) -> Result<bool> {
    if score < -25 || moves.len() < 3 {
        return Ok(false);
    }
    let white = fen.split_whitespace().nth(1) == Some("w");
    let mut position = fen.to_owned();
    let initial = material(fen, white);
    for (ply, movement) in moves.iter().take(3).enumerate() {
        position = board_rules::apply_move(&position, movement)?;
        if ply == 1 && initial - material(&position, white) < 200 {
            return Ok(false);
        }
    }
    Ok(initial - material(&position, white) >= 200)
}

pub fn candidate_lines(
    engine: &mut Stockfish,
    fen: &str,
    depth: u32,
    limit: usize,
    time_ms: u32,
) -> Result<Vec<SearchLine>> {
    let count = board_rules::legal_replies(fen)?.len().min(limit);
    if count < 2 {
        return Ok(Vec::new());
    }
    let (reached, lines) = engine.review_search(fen, depth, count, None, time_ms)?;
    if reached < 8 || lines.len() != count {
        return Ok(Vec::new());
    }
    Ok(lines)
}

pub fn brilliant_choice(fen: &str, original: &str, lines: &[SearchLine]) -> Result<Option<String>> {
    if !lines.iter().any(|line| line.moves[0] == original) {
        return Ok(None);
    }
    let best = lines[0].score;
    if best.abs() == MATE_SCORE {
        return Ok(None);
    }
    for line in lines {
        if best - line.score <= 25 && sound_sacrifice(fen, line.score, &line.moves)? {
            return Ok(Some(line.moves[0].clone()));
        }
    }
    Ok(None)
}

pub fn only_move_that_holds(lines: &[SearchLine], played: &str) -> bool {
    let [best, alternative, ..] = lines else {
        return false;
    };
    // A comparable MultiPV iteration must put this move at the top, with
    // a near-equal or better position and a clearly worse second choice.
    best.moves.first().is_some_and(|movement| movement == played)
        && (-50..MATE_SCORE).contains(&best.score)
        && alternative.score <= -150
        && best.score - alternative.score >= 125
}

// Common opening lines, replayed into position/move pairs to allow transpositions.
pub(crate) fn is_book_move(fen: &str, played: &str) -> bool {
    use std::{collections::HashSet, sync::OnceLock};
    static BOOK: OnceLock<HashSet<(String, String)>> = OnceLock::new();
    let position_key = |fen: &str| fen.split_whitespace().take(4).collect::<Vec<_>>().join(" ");
    let book = BOOK.get_or_init(|| {
        let lines = [
            "e2e4 e7e5 g1f3 b8c6 f1b5 a7a6 b5a4 g8f6 e1g1",
            "e2e4 e7e5 g1f3 b8c6 f1c4 f8c5 c2c3 g8f6 d2d4",
            "e2e4 e7e5 g1f3 b8c6 f1c4 g8f6 d2d3",
            "e2e4 e7e5 g1f3 b8c6 d2d4 e5d4 f3d4",
            "e2e4 e7e5 g1f3 g8f6 f3e5 d7d6 e5f3 f6e4",
            "e2e4 e7e5 f2f4 e5f4",
            "e2e4 c7c5 g1f3 d7d6 d2d4 c5d4 f3d4 g8f6 b1c3",
            "e2e4 c7c5 g1f3 b8c6 d2d4 c5d4 f3d4",
            "e2e4 c7c5 g1f3 e7e6 d2d4 c5d4 f3d4",
            "e2e4 e7e6 d2d4 d7d5 b1c3 g8f6",
            "e2e4 e7e6 d2d4 d7d5 e4e5 c7c5",
            "e2e4 c7c6 d2d4 d7d5 b1c3 d5e4 c3e4",
            "e2e4 d7d5 e4d5 d8d5 b1c3",
            "e2e4 d7d6 d2d4 g8f6 b1c3 g7g6",
            "d2d4 d7d5 c2c4 e7e6 b1c3 g8f6",
            "d2d4 d7d5 c2c4 d5c4 g1f3",
            "d2d4 d7d5 c2c4 c7c6 g1f3 g8f6",
            "d2d4 d7d5 g1f3 g8f6 c1f4",
            "d2d4 g8f6 c2c4 g7g6 b1c3 f8g7 e2e4 d7d6",
            "d2d4 g8f6 c2c4 e7e6 b1c3 f8b4",
            "d2d4 g8f6 c2c4 e7e6 g1f3 b7b6",
            "c2c4 e7e5 b1c3 g8f6 g2g3",
            "c2c4 g8f6 b1c3 e7e5",
            "g1f3 d7d5 c2c4",
            "g1f3 g8f6 g2g3",
        ];
        let mut entries = HashSet::new();
        for line in lines {
            let mut position = cozy_chess::Board::default().to_string();
            for movement in line.split_whitespace() {
                let Ok(after) = board_rules::apply_move(&position, movement) else {
                    break;
                };
                entries.insert((position_key(&position), movement.to_owned()));
                position = after;
            }
        }
        entries
    });
    book.contains(&(position_key(fen), played.to_owned()))
}

fn rate(engine: &mut Stockfish, job: &MoveReview) -> Result<&'static str> {
    if engine.legal_moves(&job.fen)?.len() == 1 {
        return Ok("Forced");
    }
    let (depth, lines) = engine.review_search(&job.fen, job.depth, 2, None, 450)?;
    ensure!(depth >= 8, "review did not reach depth 8");
    let best = lines.first().context("missing best line")?;
    let second = lines.get(1);
    if best.moves[0] == job.played {
        if let Some(alternative) = second {
            let advantage = best.score - alternative.score;
            if sound_sacrifice(&job.fen, best.score, &best.moves)? {
                return Ok("Brilliant");
            }
            if advantage >= 100 && alternative.score < 150 {
                return Ok("Great");
            }
        }
        return Ok("Best");
    }

    let score = if let Some(line) = second.filter(|line| line.moves[0] == job.played) {
        line.score
    } else {
        let (played_depth, forced) = engine.review_search(&job.fen, depth, 1, Some(&job.played), 450)?;
        ensure!(
            played_depth == depth,
            "move and alternative reached different review depths"
        );
        let line = forced
            .first()
            .context("missing score for the played move")?;
        ensure!(
            line.moves[0] == job.played,
            "review returned a different move"
        );
        line.score
    };
    if best.score == MATE_SCORE && score < MATE_SCORE {
        return Ok("Missed Mate");
    }
    if best.score >= 300 && score <= 75 {
        return Ok("Missed Win");
    }
    Ok(match best.score - score {
        ..=25 => "Excellent",
        26..=65 => "Good",
        66..=139 => "Inaccuracy",
        140..=249 => "Mistake",
        _ => "Blunder",
    })
}

fn material(fen: &str, white: bool) -> i32 {
    fen.split_whitespace()
        .next()
        .unwrap_or("")
        .bytes()
        .map(|piece| {
            let value = match piece.to_ascii_lowercase() {
                b'p' => 100,
                b'n' | b'b' => 300,
                b'r' => 500,
                b'q' => 900,
                _ => 0,
            };
            if piece.is_ascii_uppercase() == white {
                value
            } else {
                -value
            }
        })
        .sum()
}
