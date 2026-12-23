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
        let mut engine = match Stockfish::new(&engine_path) {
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

fn sound_sacrifice(fen: &str, line: &SearchLine) -> Result<bool> {
    if line.score < -25 || line.moves.len() < 3 {
        return Ok(false);
    }
    let white = fen.split_whitespace().nth(1) == Some("w");
    let mut position = fen.to_owned();
    let initial = material(fen, white);
    for (ply, movement) in line.moves.iter().take(3).enumerate() {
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
        if best - line.score <= 25 && sound_sacrifice(fen, line)? {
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
            if sound_sacrifice(&job.fen, best)? {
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
