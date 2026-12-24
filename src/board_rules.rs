use anyhow::{anyhow, Result};
use cozy_chess::{util, Board};

pub fn parse(fen: &str) -> Result<Board> {
    Board::from_fen(fen, false).map_err(|error| anyhow!("Invalid detected position: {error}"))
}

pub fn placement(fen: &str) -> &str {
    fen.split_whitespace().next().unwrap_or_default()
}

pub fn apply_move(fen: &str, uci: &str) -> Result<String> {
    let mut board = parse(fen)?;
    let move_ = util::parse_uci_move(&board, uci)
        .map_err(|error| anyhow!("Invalid engine move {uci}: {error}"))?;
    board
        .try_play(move_)
        .map_err(|_| anyhow!("Engine move {uci} is illegal on the tracked board"))?;
    Ok(board.to_string())
}

pub fn legal_replies(fen: &str) -> Result<Vec<(String, String)>> {
    let before = parse(fen)?;
    let mut replies = Vec::new();
    before.generate_moves(|moves| {
        for move_ in moves {
            let mut after = before.clone();
            after.play_unchecked(move_);
            replies.push((
                util::display_uci_move(&before, move_).to_string(),
                after.to_string(),
            ));
        }
        false
    });
    Ok(replies)
}

pub fn matching_reply<'a>(
    replies: &'a [(String, String)],
    observed: &str,
) -> Option<&'a (String, String)> {
    let mut matches = replies
        .iter()
        .filter(|(_, after)| placement(after).eq_ignore_ascii_case(observed));
    let reply = matches.next()?;
    if matches.next().is_some() {
        None
    } else {
        Some(reply)
    }
}

/// Match a unique reply when one unchanged square is misread. Every square
/// changed by the move must still match the legal position.
pub fn reply_with_one_bad_square<'a>(
    before: &str,
    replies: &'a [(String, String)],
    observed: &str,
) -> Option<&'a (String, String)> {
    fn expand(fen: &str) -> Vec<u8> {
        let mut expanded = Vec::with_capacity(64);
        for byte in placement(fen).bytes().filter(|&byte| byte != b'/') {
            if byte.is_ascii_digit() {
                expanded.resize(expanded.len() + usize::from(byte - b'0'), b' ');
            } else {
                expanded.push(byte.to_ascii_lowercase());
            }
        }
        expanded
    }

    let before = expand(before);
    let observed = expand(observed);
    if before.len() != 64 || observed.len() != 64 {
        return None;
    }
    let mut matches = replies.iter().filter(|(_, fen)| {
        let after = expand(fen);
        let mut errors = 0;
        let mut changed_squares = 0;
        for ((&old, &new), &seen) in before.iter().zip(&after).zip(&observed) {
            if old != new {
                changed_squares += 1;
                if new != seen {
                    return false;
                }
            } else if new != seen {
                errors += 1;
            }
        }
        changed_squares >= 2 && errors == 1
    });
    let reply = matches.next()?;
    if matches.next().is_some() {
        None
    } else {
        Some(reply)
    }
}

/// Recover only an observed castle when the game began without move history.
pub fn inferred_castles(fen: &str, rights: &str) -> Vec<(String, String)> {
    let fields: Vec<_> = fen.split_whitespace().collect();
    let mut castles = Vec::new();
    for (right, movement) in [('K', "e1g1"), ('Q', "e1c1"), ('k', "e8g8"), ('q', "e8c8")] {
        if !rights.contains(right) || fields[2].contains(right)
            || (fields[1] == "w") != right.is_ascii_uppercase()
        {
            continue;
        }
        let augmented = if fields[2] == "-" { right.to_string() } else { format!("{}{right}", fields[2]) };
        let mut candidate_fields = fields.clone();
        candidate_fields[2] = &augmented;
        let candidate = candidate_fields.join(" ");
        if let Ok(after) = apply_move(&candidate, movement) {
            castles.push((movement.to_owned(), after));
        }
    }
    castles
}

#[cfg(test)]
#[test]
fn recovers_castle_from_logged_midgame_position() {
    let before = "r1bqkb1r/pppp1ppp/2n2n2/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w - - 0 1";
    let after = "r1bqkb1r/pppp1ppp/2n2n2/1B2p3/4P3/5N2/PPPP1PPP/RNBQ1RK1";
    let replies = inferred_castles(before, "KQ");
    assert_eq!(matching_reply(&replies, after).unwrap().0, "e1g1");
    assert!(inferred_castles(before, "").is_empty());
    assert!(matching_reply(&replies, "r1bqkb1r/pppp1ppp/2n2n2/1B2p3/4P3/5N2/PPPP1PPP/RNBQ2K1").is_none());
}
