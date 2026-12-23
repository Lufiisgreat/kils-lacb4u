use imageproc::image::{DynamicImage, GenericImageView};

pub fn piece_name(role: char) -> &'static str {
    match role {
        'q' => "queen",
        'r' => "rook",
        'b' => "bishop",
        'n' => "knight",
        _ => "piece",
    }
}

/// This picker starts on the destination square and opens towards the middle
/// of the board. Keep the pre-move geometry because the picker covers a file.
pub struct Picker {
    x: f32,
    y: f32,
    tile_w: f32,
    tile_h: f32,
    direction: f32,
    file: u8,
}

impl Picker {
    pub fn new(board: &[f32], square: &str, white_pov: bool) -> Option<Self> {
        let &[file @ b'a'..=b'h', rank @ (b'1' | b'8')] = square.as_bytes() else {
            return None;
        };
        let file = if white_pov { file - b'a' } else { b'h' - file };
        let at_top = (rank == b'8') == white_pov;
        let tile_w = board[2] / 8.0;
        let tile_h = board[3] / 8.0;
        if tile_w < 8.0 || tile_h < 8.0 {
            return None;
        }
        Some(Self {
            x: board[0] + (f32::from(file) + 0.5) * tile_w,
            y: board[1] + (if at_top { 0.5 } else { 7.5 }) * tile_h,
            tile_w,
            tile_h,
            direction: if at_top { 1.0 } else { -1.0 },
            file,
        })
    }

    pub fn is_visible(&self, image: &DynamicImage) -> bool {
        // The background is a neutral dark strip across four tiles. Sample
        // the margins away from the pieces, leaving room for a hovered tile.
        let mut contrasting_rows = 0;
        for index in 0..4 {
            let y = self.y + self.direction * self.tile_h * index as f32;
            let mut dark_samples = 0;
            for dx in [-0.39, 0.39] {
                for dy in [-0.22, 0.0, 0.22] {
                    if sample(image, self.x + dx * self.tile_w, y + dy * self.tile_h)
                        .is_some_and(is_menu_color)
                    {
                        dark_samples += 1;
                    }
                }
            }
            if dark_samples < 5 {
                return false;
            }

            let neighbor_is_lighter = [
                (self.file > 0, self.x - 0.55 * self.tile_w),
                (self.file < 7, self.x + 0.55 * self.tile_w),
            ]
            .into_iter()
            .filter(|(available, _)| *available)
            .any(|(_, x)| {
                [-0.19, 0.19].into_iter().any(|dy| {
                    sample(image, x, y + dy * self.tile_h)
                        .is_some_and(|color| *color.iter().max().unwrap_or(&0) > 100)
                })
            });
            contrasting_rows += usize::from(neighbor_is_lighter);
        }
        contrasting_rows >= 3
    }

    pub fn option(&self, role: char) -> Option<(u32, u32)> {
        let offset = ['q', 'r', 'b', 'n']
            .iter()
            .position(|&piece| piece == role)?;
        let y = self.y + self.direction * self.tile_h * offset as f32;
        Some((self.x.round() as u32, y.round() as u32))
    }
}

fn sample(image: &DynamicImage, x: f32, y: f32) -> Option<[u8; 3]> {
    let (x, y) = (x.round(), y.round());
    if x < 0.0 || y < 0.0 || x >= image.width() as f32 || y >= image.height() as f32 {
        return None;
    }
    let [r, g, b, _] = image.get_pixel(x as u32, y as u32).0;
    Some([r, g, b])
}

fn is_menu_color(color: [u8; 3]) -> bool {
    let high = color[0].max(color[1]).max(color[2]);
    let low = color[0].min(color[1]).min(color[2]);
    high <= 75 && high - low <= 20
}
