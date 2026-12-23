use anyhow::{anyhow, Result};
use cozy_chess::{util, Board, Piece, Square};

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

/// Accept a fresh reconstruction only if ownership and material still agree
/// with the move we sent and a plausible reply. The turn must be checked separately.
pub fn plausible_recovery(expected: &str, observed: &str) -> bool {
    let (Ok(expected), Ok(observed)) = (parse(expected), parse(observed)) else {
        return false;
    };
    let opponent = expected.side_to_move();
    let player = !opponent;
    if observed.side_to_move() != player {
        return false;
    }
    let our_expected = expected.colors(player).len();
    let our_observed = observed.colors(player).len();
    if observed.colors(opponent).len() != expected.colors(opponent).len()
        || our_observed > our_expected
        || our_expected - our_observed > 1
    {
        return false;
    }
    let mut changes = 0;
    for square in Square::ALL {
        let expected_piece = expected.piece_on(square);
        let actual_piece = observed.piece_on(square);
        let expected_side = expected.color_on(square);
        let actual_side = observed.color_on(square);
        if expected_piece == actual_piece && expected_side == actual_side {
            continue;
        }
        if expected_piece == actual_piece && expected_side != actual_side {
            // A replacement capture can legitimately swap two pieces of the same kind.
            if expected_side != Some(player) || actual_side != Some(opponent) {
                return false;
            }
        }
        if expected_piece == Some(Piece::King) && expected_side == Some(player) {
            return false;
        }
        changes += 1;
    }
    (2..=4).contains(&changes)
}
