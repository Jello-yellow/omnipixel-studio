"""Picture engine: layers, blend modes, filters and colour work."""

from omp_core.runtime import bind_live_globals, use_live_globals

bind_live_globals(globals())

class PhotoshopEngine:
    """Multi-layer compositing engine + non-destructive global adjustments."""

    def __init__(self):
        self.layers = []
        self.active_layer_idx = 0
        self.style_reference = None
        self.canvas_size = None  # (W, H)
        self.selection = None    # float32 (H, W) in [0, 1], None = everything
        self.params = dict(DEFAULT_PARAMS)
        self.groups = []         # [{"name": str, "visible": bool, "opacity": float}]
        self.version = 0         # bumps on every document change
        self.last_scene = None   # 3D scene read from a project file
        self.last_timeline = None  # keyframe timeline read from a project file
        self._tile_state = None  # last composite, for small dirty-box updates
        self._cached_composite = None
        self._cached_alpha = None

    # ---------------- file input ----------------
    def _read_file_to_rgba(self, path):
        ext = os.path.splitext(path)[1].lower()

        if ext in RAW_EXTS and ext != '.tif':
            if not HAS_RAWPY:
                raise RuntimeError("rawpy is not installed. Run: pip install rawpy")
            with rawpy.imread(path) as raw:
                rgb = raw.postprocess(use_camera_wb=True, output_bps=16)
                rgb_f = rgb.astype(np.float32) / 65535.0
                alpha = np.ones((rgb_f.shape[0], rgb_f.shape[1], 1), dtype=np.float32)
                return np.concatenate([rgb_f, alpha], axis=2)
        img = Image.open(path)
        return self._pil_to_rgba_float(img)

    @staticmethod
    def _pil_to_rgba_float(img):
        """Make float RGBA. Convert a camera profile to sRGB first."""
        icc = None
        try:
            icc = img.info.get("icc_profile")
        except Exception:
            icc = None
        if icc:
            try:
                src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
                srgb = ImageCms.createProfile("sRGB")
                # Keep the clear channel: a colour profile must not flatten it.
                clear = None
                if img.mode in ("RGBA", "LA", "PA", "RGBa", "La"):
                    clear = img.getchannel("A").copy()
                elif img.mode == "P" and "transparency" in img.info:
                    clear = img.convert("RGBA").getchannel("A").copy()
                img = ImageCms.profileToProfile(img.convert("RGB"), src, srgb,
                                                outputMode="RGB")
                if clear is not None:
                    img = img.convert("RGBA")
                    img.putalpha(clear)
            except Exception:
                pass
        return np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0

    def load_base_image(self, path):
        if os.path.splitext(path)[1].lower() == ".psd":
            parsed = read_psd_layers(path)
            if parsed is not None:
                w, h, layers = parsed
                self.canvas_size = (w, h)
                self.layers = layers
                self.active_layer_idx = len(layers) - 1
                self.selection = None
                self.groups = []
                return True
        rgba = self._read_file_to_rgba(path)
        h, w = rgba.shape[:2]
        self.canvas_size = (w, h)
        self.layers = [Layer("Background", rgba)]
        self.active_layer_idx = 0
        self.selection = None
        self.groups = []
        return True

    def add_image_layer(self, path):
        if self.canvas_size is None:
            self.load_base_image(path)
            return
        rgba = self._read_file_to_rgba(path)
        cw, ch = self.canvas_size
        ih, iw = rgba.shape[:2]
        if (iw, ih) != (cw, ch):
            rgba = cv2.resize(rgba, (cw, ch), interpolation=cv2.INTER_AREA)
        name = os.path.basename(path)
        self.layers.append(Layer(name, rgba))
        self.active_layer_idx = len(self.layers) - 1

    def add_blank_layer(self, name=None):
        if self.canvas_size is None:
            self.canvas_size = (1280, 800)
            bg = np.ones((800, 1280, 4), dtype=np.float32)
            self.layers = [Layer("Background", bg)]
            self.active_layer_idx = 0
            return
        cw, ch = self.canvas_size
        blank = np.zeros((ch, cw, 4), dtype=np.float32)
        layer_name = name or f"Layer {len(self.layers)}"
        self.layers.append(Layer(layer_name, blank))
        self.active_layer_idx = len(self.layers) - 1

    def add_adjustment_layer(self, kind="curves", params=None):
        """Add a live adjustment layer above the active layer."""
        if self.canvas_size is None:
            self.add_blank_layer()
        adj = default_adjustment(kind)
        if params:
            adj.update(params)
        name = adjustment_label(adj)
        base, n = name, 1
        while any(l.name == name for l in self.layers):
            n += 1
            name = f"{base} {n}"
        layer = Layer(name, np.zeros((1, 1, 4), dtype=np.float32))
        layer.adjust = adj
        index = min(len(self.layers), self.active_layer_idx + 1) if self.layers else 0
        self.layers.insert(index, layer)
        self.active_layer_idx = index
        return layer

    def add_solid_layer(self, color, name="Solid Color"):
        if self.canvas_size is None:
            self.add_blank_layer()
            return
        cw, ch = self.canvas_size
        arr = np.zeros((ch, cw, 4), dtype=np.float32)
        arr[..., 0] = color[0] / 255.0
        arr[..., 1] = color[1] / 255.0
        arr[..., 2] = color[2] / 255.0
        arr[..., 3] = 1.0
        self.layers.append(Layer(name, arr))
        self.active_layer_idx = len(self.layers) - 1

    @staticmethod
    def _load_font(font_name, size):
        candidates = []
        if font_name:
            candidates.append(font_name)
        candidates += ["arial.ttf", "segoeui.ttf", "times.ttf", "georgia.ttf",
                       "impact.ttf", "consola.ttf", "Verdana.ttf", "DejaVuSans.ttf"]
        for cand in candidates:
            try:
                return ImageFont.truetype(cand, int(size))
            except Exception:
                continue
        return ImageFont.load_default()

    def render_text_rgba(self, info):
        if self.canvas_size is None:
            return None
        cw, ch = self.canvas_size
        pil_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        draw = ImageDraw.Draw(pil_layer)
        font = self._load_font(info.get("font"), info.get("size", 64))
        color = info.get("color", [255, 255, 255])
        pos = info.get("pos", [0, 0])
        draw.text((int(pos[0]), int(pos[1])), str(info.get("text", "")),
                  fill=(int(color[0]), int(color[1]), int(color[2]), 255), font=font)
        return np.asarray(pil_layer, dtype=np.float32) / 255.0

    def add_text_layer(self, text, color_rgb=(255, 255, 255), font_size=64,
                       pos=(100, 100), font_name=None):
        if self.canvas_size is None:
            self.add_blank_layer()
        info = {"text": str(text),
                "color": [int(color_rgb[0]), int(color_rgb[1]), int(color_rgb[2])],
                "size": int(font_size),
                "pos": [int(pos[0]), int(pos[1])], "font": font_name}
        rgba = self.render_text_rgba(info)
        layer = Layer(f"Text: {str(text)[:15]}", rgba)
        layer.text_info = info
        self.layers.append(layer)
        self.active_layer_idx = len(self.layers) - 1

    def update_text_layer(self, layer, info=None):
        """Draw a text layer again from its stored values."""
        if layer is None or not layer.text_info:
            return False
        if info:
            layer.text_info.update(info)
        rgba = self.render_text_rgba(layer.text_info)
        if rgba is None:
            return False
        layer.rgba = rgba
        layer.name = f"Text: {str(layer.text_info.get('text', ''))[:15]}"
        touch_layer(layer, full=True)
        return True

    def load_style_reference(self, path):
        img = Image.open(path).convert("RGB")
        self.style_reference = np.asarray(img, dtype=np.float32) / 255.0

    # ---------------- layer stack ----------------
    def active_layer(self):
        if not self.layers:
            return None
        self.active_layer_idx = max(0, min(len(self.layers) - 1, self.active_layer_idx))
        return self.layers[self.active_layer_idx]

    def selection_at(self, w, h):
        """Return a selection mask for the given size, or None."""
        if self.selection is None:
            return None
        if self.selection.shape[:2] == (h, w):
            return self.selection
        return cv2.resize(self.selection, (w, h), interpolation=cv2.INTER_LINEAR)

    def group_info(self, name):
        for grp in self.groups:
            if grp.get("name") == name:
                return grp
        return None

    def add_group(self, name=None):
        name = (name or f"Group {len(self.groups) + 1}").strip() or "Group"
        base, i = name, 1
        while self.group_info(name) is not None:
            i += 1
            name = f"{base} {i}"
        self.groups.append({"name": name, "visible": True, "opacity": 1.0,
                            "blend": "Normal"})
        return name

    def rename_group(self, old, new):
        new = (new or "").strip()
        if not new or self.group_info(new) is not None:
            return False
        grp = self.group_info(old)
        if grp is None:
            return False
        grp["name"] = new
        for layer in self.layers:
            if layer.group == old:
                layer.group = new
        return True

    def delete_group(self, name):
        grp = self.group_info(name)
        if grp is None:
            return False
        self.groups.remove(grp)
        for layer in self.layers:
            if layer.group == name:
                layer.group = None
        return True

    def group_names(self):
        return [g["name"] for g in self.groups]

    def _prepare_stack(self, layers, tw, th, cw, ch):
        """Resize every layer once, so each band of rows can share the arrays."""
        prepared = []
        for layer in layers:
            if not layer.visible or layer.opacity <= 0.0:
                prepared.append((layer, None, None, None, "skip"))
                continue
            if is_adjustment(layer):
                mask = layer.mask
                if mask is not None and mask.shape[:2] != (th, tw):
                    mask = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_LINEAR)
                prepared.append((layer, None, mask, None, "adjust"))
                continue
            l_rgba = layer.rgba
            l_mask = layer.mask
            if (tw, th) != (cw, ch):
                # Small copy from the preview cache: an unchanged layer comes
                # from memory, and a brush dab resizes only its dirty box.
                try:
                    l_rgba, l_mask = omp_preview_cache.preview_arrays(layer, tw, th)
                except Exception:
                    l_rgba = cv2.resize(l_rgba, (tw, th), interpolation=cv2.INTER_AREA)
                    if l_mask is not None:
                        l_mask = cv2.resize(l_mask, (tw, th),
                                            interpolation=cv2.INTER_LINEAR)
            plate = None
            if layer_has_effects(layer):
                plate = render_layer_effects(l_rgba, layer.effects)
            prepared.append((layer, l_rgba, l_mask, plate, "paint"))
        return prepared

    def _stack_band(self, prepared, tw, y0, y1, rgb=None, acc=None,
                    allow_card=None):
        """Composite the prepared layers over one band of rows."""
        height = max(0, int(y1) - int(y0))
        if rgb is None:
            rgb = np.zeros((height, tw, 3), dtype=np.float32)
        if acc is None:
            acc = np.zeros((height, tw, 1), dtype=np.float32)
        prev_alpha = None
        for layer, l_rgba, l_mask, plate, kind in prepared:
            if kind == "skip":
                prev_alpha = None
                continue

            if kind == "adjust":
                # A live adjustment: bend the layers under it, keep their alpha.
                straight = np.clip(rgb / np.maximum(acc, 1e-4), 0.0, 1.0)
                adjusted = apply_adjustment(straight, layer.adjust)
                amount = np.float32(max(0.0, min(1.0, float(layer.opacity))))
                if l_mask is not None:
                    amount = l_mask[y0:y1, :, None] * amount
                rgb = (adjusted * acc) * amount + rgb * (1.0 - amount)
                prev_alpha = None
                continue

            if plate is not None:
                e_rgb, e_a = plate
                e_rgb = e_rgb[y0:y1]
                e_a = e_a[y0:y1]
                rgb = e_rgb * e_a + rgb * (1.0 - e_a)
                acc = e_a + acc * (1.0 - e_a)

            src_rgb = l_rgba[y0:y1, :, :3]
            own_a = l_rgba[y0:y1, :, 3:4]
            src_a = own_a * layer.opacity
            if l_mask is not None:
                src_a = src_a * l_mask[y0:y1, :, None]
            if getattr(layer, "clipped", False) and prev_alpha is not None:
                src_a = src_a * prev_alpha

            src_alpha = np.ascontiguousarray(src_a, dtype=np.float32)
            card_rgb = None
            # The graphics card takes the expensive modes when the picture is
            # big and the CPU has no compiled blend kernel. Simple modes stay
            # on the CPU kernel, and a small preview never leaves the CPU.
            if layer.blend_mode in CARD_BLEND_MODES and allow_card:
                try:
                    card_rgb = card_backend.blend_layer_card(
                        rgb, src_rgb, src_alpha, layer.blend_mode,
                        min_pixels=0)
                except Exception as _card_exc:
                    omp_support.log_error("Card blend band", _card_exc)
                    card_rgb = None
            if card_rgb is not None:
                rgb = card_rgb
                acc = src_alpha + acc * (1.0 - src_alpha)
            else:
                # One pass for blend and source-over (compiled when Numba is here).
                rgb, acc = omp_blend.compose_layer(
                    rgb, acc, src_rgb, src_alpha, layer.blend_mode)
            prev_alpha = own_a
            if l_mask is not None:
                prev_alpha = prev_alpha * l_mask[y0:y1, :, None]

        return rgb, acc

    def _composite_stack(self, layers, tw, th, cw, ch, rgb=None, acc=None):
        """Composite a list of layers. Returns premultiplied colour and alpha."""
        prepared = self._prepare_stack(layers, tw, th, cw, ch)
        return self._stack_band(prepared, tw, 0, th, rgb, acc)

    def _build_plan(self, preview_scale=1.0):
        """Prepare every layer once for a composite at this scale."""
        cw, ch = self.canvas_size
        if preview_scale < 1.0:
            tw, th = max(1, int(cw * preview_scale)), max(1, int(ch * preview_scale))
        else:
            tw, th = cw, ch

        segments = []
        for layer in self.layers:
            g = getattr(layer, "group", None)
            if segments and segments[-1][0] == g:
                segments[-1][1].append(layer)
            else:
                segments.append((g, [layer]))

        # Resize every layer once, then let the bands share the arrays.
        plan = []
        for gname, members in segments:
            prepared = self._prepare_stack(members, tw, th, cw, ch)
            if not gname:
                plan.append((prepared, None))
                continue
            info = self.group_info(gname)
            if info is not None and not info.get("visible", True):
                continue
            opacity = 1.0 if info is None else float(info.get("opacity", 1.0))
            blend = "Normal" if info is None else info.get("blend", "Normal")
            if opacity >= 0.999 and blend == "Normal":
                # Plain group: merge the run straight into the stack.
                plan.append((prepared, None))
            else:
                plan.append((prepared, (opacity, blend)))
        return plan, tw, th

    def _run_plan(self, plan, tw, y0, y1, allow_card=None):
        """Composite rows y0..y1 of a prepared plan."""
        height = max(0, int(y1) - int(y0))
        rgb = np.zeros((height, tw, 3), dtype=np.float32)
        acc = np.zeros((height, tw, 1), dtype=np.float32)
        for prepared, group in plan:
            if group is None:
                rgb, acc = self._stack_band(prepared, tw, y0, y1, rgb, acc,
                                            allow_card=allow_card)
                continue
            opacity, blend = group
            r_rgb, r_a = self._stack_band(prepared, tw, y0, y1,
                                          allow_card=allow_card)
            straight = r_rgb / np.maximum(r_a, 1e-4)
            a = r_a * opacity
            rgb = blend_rgb(rgb, straight, blend) * a + rgb * (1.0 - a)
            acc = a + acc * (1.0 - a)
        return rgb, acc

    def _composite(self, preview_scale=1.0):
        if not self.layers or self.canvas_size is None:
            return None, None
        plan, tw, th = self._build_plan(preview_scale)
        # Compile the blend kernels before the band threads start, so every
        # band uses the same fast path on a big picture.
        if tw * th >= omp_blend.JIT_MIN_PIXELS:
            try:
                omp_blend.warm_up()
            except Exception:
                pass
        # The card decision is made for the whole picture, not for one band,
        # so a banded and a single-band composite give the same pixels.
        allow_card = (tw * th >= CARD_BLEND_MIN_PIXELS
                      and card_blend_enabled())
        bands = _band_ranges(th, tw, len(self.layers))
        if len(bands) <= 1 or allow_card:
            return self._run_plan(plan, tw, 0, th, allow_card=allow_card)
        parts = _run_bands(lambda y0, y1: self._run_plan(plan, tw, y0, y1),
                           bands)
        if parts is None:
            return self._run_plan(plan, tw, 0, th,
                                  allow_card=allow_card)
        return (np.concatenate([part[0] for part in parts], axis=0),
                np.concatenate([part[1] for part in parts], axis=0))

    def make_preview_engine(self, scale):
        """Small copy of the document for a fast on-screen preview."""
        return build_preview_engine(preview_snapshot(self, scale))

    def _state_keys(self):
        """Exact keys for the cache: what the stack is, and what pixels it has.

        ``structure`` holds every property that changes how a layer looks
        (order, opacity, blend, mask array, effects, adjustment). ``pixels``
        holds the exact version counter of every layer.
        """
        structure = [self.canvas_size]
        pixels = []
        for layer in self.layers:
            effects = getattr(layer, "effects", None)
            structure.append((
                bool(layer.visible), round(float(layer.opacity), 3),
                layer.blend_mode, bool(getattr(layer, "clipped", False)),
                getattr(layer, "group", None),
                json.dumps(layer.adjust, sort_keys=True) if layer.adjust else "",
                json.dumps(effects, sort_keys=True) if effects else "",
                None if layer.mask is None else (id(layer.mask), layer.mask.shape,
                                                 _small_signature(layer.mask)),
            ))
            pixels.append((id(layer.rgba), layer.rgba.shape,
                           int(getattr(layer, "version", 0)),
                           _small_signature(layer.rgba)))
        for g in self.groups:
            structure.append(("group", g.get("name"),
                              bool(g.get("visible", True)),
                              round(float(g.get("opacity", 1.0)), 3),
                              g.get("blend")))
        return tuple(structure), tuple(pixels)

    def layer_key(self):
        """Exact summary of the layers: structure plus pixel versions."""
        return self._state_keys()

    @staticmethod
    def _dirty_tile_ranges(old_pixels, layers, th, tw, tile_rows=128):
        """Row bands to merge again after a small in-place change.

        None means the change cannot be patched (a whole layer moved, a new
        array, or a change with no dirty box).
        """
        if old_pixels is None or len(old_pixels) != len(layers):
            return None
        spans = []
        changed = False
        for index, layer in enumerate(layers):
            old_id, old_shape, old_version, old_sig = old_pixels[index]
            rgba = layer.rgba
            version = int(getattr(layer, "version", 0))
            if (old_id == id(rgba) and old_shape == rgba.shape
                    and old_version == version
                    and old_sig == _small_signature(rgba)):
                continue
            # Something changed. It can be patched only when the version went
            # up and a dirty box was recorded. A small preview copy may be a
            # new array from a whole resize, so the id may differ.
            if old_shape != rgba.shape or old_version == version:
                return None
            rect = getattr(layer, "dirty_rect", None)
            if rect is None or bool(getattr(layer, "dirty_full", False)):
                return None
            changed = True
            lh, lw = rgba.shape[:2]
            if lh <= 0 or lw <= 0:
                return None
            x0, y0, x1, y1 = rect
            scale_y = float(th) / float(lh)
            y0 = max(0, int(math.floor(y0 * scale_y)) - 2)
            y1 = min(th, int(math.ceil(y1 * scale_y)) + 2)
            if y1 <= y0:
                continue
            y0 = (y0 // tile_rows) * tile_rows
            y1 = min(th, ((y1 + tile_rows - 1) // tile_rows) * tile_rows)
            spans.append((y0, y1))
        if not changed:
            return None
        if not spans:
            return None
        spans.sort()
        merged = [list(spans[0])]
        for y0, y1 in spans[1:]:
            if y0 <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], y1)
            else:
                merged.append([y0, y1])
        return [tuple(span) for span in merged]

    def composite_layers(self, preview_scale=1.0):
        # The merge is reused while the layers stay the same, so a slider drag
        # only runs the colour steps. A small edit patches only dirty tiles.
        scale = round(float(preview_scale), 6)
        structure, pixels = self._state_keys()
        key = (scale, (structure, pixels))
        cached = getattr(self, "_cached_composite", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        state = self._tile_state
        if (state is not None and cached is not None
                and state.get("scale") == scale
                and state.get("structure") == structure
                and cached[1] is not None
                and cached[1].shape[0] * cached[1].shape[1] > 0):
            th_shape, tw_shape = cached[1].shape[:2]
            ranges = self._dirty_tile_ranges(state.get("pixels"), self.layers,
                                             th_shape, tw_shape)
            if ranges:
                try:
                    plan, tw, th = self._build_plan(preview_scale)
                except Exception:
                    plan = None
                if plan is not None and (th, tw) == (th_shape, tw_shape):
                    rgb = cached[1]
                    cached_alpha = getattr(self, "_cached_alpha", None)
                    alpha = cached_alpha[1] if cached_alpha else None
                    full_pixels = th_shape * tw_shape
                    allow_card = (full_pixels >= CARD_BLEND_MIN_PIXELS
                                  and card_blend_enabled())
                    for y0, y1 in ranges:
                        try:
                            part_rgb, part_acc = self._run_plan(
                                plan, tw, y0, y1, allow_card=allow_card)
                        except Exception:
                            plan = None
                            break
                        rgb[y0:y1] = part_rgb
                        if alpha is not None:
                            alpha[y0:y1] = part_acc
                    if plan is not None:
                        for layer, px in zip(self.layers, pixels):
                            consume_dirty(layer, px[2])
                        self._cached_composite = (key, rgb)
                        self._cached_alpha = (key, alpha)
                        self._tile_state = {"scale": scale,
                                            "structure": structure,
                                            "pixels": pixels,
                                            "shape": (th, tw)}
                        return rgb
        rgb, alpha = self._composite(preview_scale)
        if rgb is not None:
            self._cached_composite = (key, rgb)
            self._cached_alpha = (key, alpha)
            self._tile_state = {"scale": scale, "structure": structure,
                                "pixels": pixels, "shape": rgb.shape[:2]}
            for layer, px in zip(self.layers, pixels):
                consume_dirty(layer, px[2])
        return rgb

    def flatten_to_layer(self):
        rgb, a = self._composite(1.0)
        if rgb is None:
            return
        rgba = np.concatenate([rgb, a], axis=2).astype(np.float32)
        self.layers = [Layer("Flattened", rgba)]
        self.active_layer_idx = 0

    def merge_down(self):
        i = self.active_layer_idx
        if len(self.layers) < 2 or i == 0:
            return False
        top = self.layers[i]
        bot = self.layers[i - 1]
        a_top = top.rgba[:, :, 3:4] * top.opacity
        if top.mask is not None:
            a_top = a_top * top.mask[:, :, None]
        blended = blend_rgb(bot.rgba[:, :, :3], top.rgba[:, :, :3], top.blend_mode)
        a_bot = bot.rgba[:, :, 3:4] * bot.opacity
        out_rgb = blended * a_top + bot.rgba[:, :, :3] * (1.0 - a_top)
        out_a = a_top + a_bot * (1.0 - a_top)
        new_rgba = np.concatenate([out_rgb, out_a], axis=2).astype(np.float32)
        bot.rgba = new_rgba
        bot.mask = None
        bot.opacity = 1.0
        bot.blend_mode = "Normal"
        bot.name = f"{bot.name} + {top.name}"
        touch_layer(bot, full=True)
        self.layers.pop(i)
        self.active_layer_idx = i - 1
        return True

    # ---------------- adjust with selection clipping ----------------
    def _apply_to_active(self, new_rgb, new_alpha=None):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            layer.rgba[:, :, :3] = new_rgb
            if new_alpha is not None:
                layer.rgba[:, :, 3:4] = new_alpha
        else:
            m = sel[:, :, None]
            layer.rgba[:, :, :3] = new_rgb * m + layer.rgba[:, :, :3] * (1.0 - m)
            if new_alpha is not None:
                layer.rgba[:, :, 3:4] = new_alpha * m + layer.rgba[:, :, 3:4] * (1.0 - m)
        touch_layer(layer, full=True)

    def apply_filter_to_active(self, key, amount=1.0):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        self._apply_to_active(self.filtered(layer.rgba[:, :, :3], key, amount))

    # ---------------- non-destructive render ----------------
    def render_unadjusted(self, preview_scale=1.0):
        comp = self.composite_layers(preview_scale)
        if comp is None:
            return None
        return np.ascontiguousarray(np.clip(comp * 255.0, 0, 255).astype(np.uint8))

    def _auto_levels(self, img):
        lo = np.percentile(img, 1.0)
        hi = np.percentile(img, 99.0)
        if hi - lo < 1e-4:
            return img
        return np.clip((img - lo) / (hi - lo), 0.0, 1.0)

    def render(self, preview_scale=1.0):
        img = self.composite_layers(preview_scale)
        if img is None:
            return None
        cached = getattr(self, "_cached_composite", None)
        if cached is not None and img is cached[1]:
            img = img.copy()   # keep the cached composite clean
        img = np.asarray(img, dtype=np.float32)
        if not img.flags["WRITEABLE"] or not img.flags["C_CONTIGUOUS"]:
            img = np.ascontiguousarray(img, dtype=np.float32).copy()
        p = self.params

        # The graphics card does the tone and colour steps when it can. The
        # CPU steps below then see neutral values and leave the picture alone.
        gpu_img, gpu_done = gpu_tone_colour(img, p)
        if gpu_img is not None:
            img = np.ascontiguousarray(gpu_img, dtype=np.float32)
            if not img.flags["WRITEABLE"]:
                img = img.copy()
            p = dict(p)
            for key in gpu_done:
                p[key] = TONE_COLOUR_NEUTRAL.get(
                    key, GPU_DETAIL_NEUTRAL.get(key, 0.0))

        # TONE: all in place on one array, with no full-size temporaries.
        if p["exposure"] != 0.0:
            img *= np.float32(2.0 ** p["exposure"])
        if p["contrast"] != 1.0:
            img -= np.float32(0.5)
            img *= np.float32(p["contrast"])
            img += np.float32(0.5)
        if p["highlights"] != 0.0 or p["shadows"] != 0.0:
            lum = _lum(np.clip(img, 0, 1))
            if p["highlights"] != 0.0:
                img += (lum * lum) * np.float32(p["highlights"] * 0.6)
            if p["shadows"] != 0.0:
                inv = np.float32(1.0) - lum
                img += (inv * inv) * np.float32(p["shadows"] * 0.6)
        if p["blacks"] != 0.0:
            bp = p["blacks"] * 0.2
            img -= np.float32(bp)
            np.divide(img, np.float32(max(1e-3, 1.0 - bp)), out=img)
        if p["whites"] != 0.0:
            np.divide(img, np.float32(max(1e-3, 1.0 - p["whites"] * 0.2)), out=img)
        if p["gamma"] != 1.0:
            np.clip(img, 0.0, 1.0, out=img)
            np.power(img, np.float32(1.0 / max(0.05, p["gamma"])), out=img)

        # COLOR
        if p["temperature"] != 0.0:
            w = p["temperature"] * 0.15
            img[:, :, 0] += w
            img[:, :, 2] -= w
        if p["tint"] != 0.0:
            img[:, :, 1] -= p["tint"] * 0.1
        if p["hue"] != 0.0:
            hsv = cv2.cvtColor(np.clip(img, 0, 1).astype(np.float32), cv2.COLOR_RGB2HSV)
            hsv[..., 0] = (hsv[..., 0] + p["hue"]) % 360.0
            img = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
            if not img.flags["WRITEABLE"] or not img.flags["C_CONTIGUOUS"]:
                img = np.ascontiguousarray(img, dtype=np.float32).copy()
        if p["saturation"] != 1.0:
            gray = np.dot(img[..., :3], [0.299, 0.587, 0.114])[..., None]
            img -= gray
            img *= np.float32(p["saturation"])
            img += gray
        if p["vibrance"] != 0.0:
            gray = np.dot(img[..., :3], [0.299, 0.587, 0.114])[..., None]
            sat = np.clip(img, 0, 1).max(-1, keepdims=True) - np.clip(img, 0, 1).min(-1, keepdims=True)
            img -= gray
            img *= (np.float32(1.0) + np.float32(p["vibrance"]) *
                    (np.float32(1.0) - sat))
            img += gray
        if p["lightness"] != 0.0:
            img += np.float32(p["lightness"] * 0.3)

        # DETAIL
        if p["clarity"] > 0.0:
            blur = cv2.GaussianBlur(img, (0, 0), sigmaX=5.0)
            img = cv2.addWeighted(img, 1.0 + p["clarity"], blur, -p["clarity"], 0)
        if p["dehaze"] > 0.0:
            maxc = np.clip(img, 0, 1).max(-1).astype(np.float32)
            dark = cv2.erode(maxc, np.ones((15, 15), np.uint8))
            air = float(np.clip(dark.mean(), 0.2, 1.0))
            trans = np.clip(1.0 - 0.9 * (dark / max(air, 1e-3)), 0.1, 1.0)[..., None]
            dehazed = np.clip((img - air) / trans + air, 0.0, 1.0)
            img = img * (1.0 - p["dehaze"]) + dehazed * p["dehaze"]
        if p["sharpness"] > 0.0:
            blur = cv2.GaussianBlur(img, (0, 0), 1.5)
            img = img + (img - blur) * p["sharpness"] * 2.0
        if p["noise_reduction"] > 0.0:
            img = cv2.bilateralFilter(np.clip(img, 0, 1).astype(np.float32), 5,
                                      20.0 + p["noise_reduction"] * 60.0, 9.0)

        # NEXT-GEN LABS
        if p["relight_intensity"] > 0.0:
            h, w = img.shape[:2]
            lum = cv2.cvtColor(np.clip(img, 0, 1), cv2.COLOR_RGB2GRAY)
            depth = cv2.GaussianBlur(lum, (0, 0), sigmaX=max(1.0, max(h, w) * 0.05))
            y_grid, x_grid = np.ogrid[0:h, 0:w]
            lx, ly = p["relight_x"] * w, p["relight_y"] * h
            dist = np.sqrt((x_grid - lx) ** 2 + (y_grid - ly) ** 2) / max(1, max(h, w))
            light_mask = (np.exp(-dist * 3.0) * (0.5 + depth)).astype(np.float32)
            img = img + (light_mask[..., None] * p["relight_intensity"] * 0.6)

        if self.style_reference is not None and p["style_dna_strength"] > 0.0:
            src_lab = cv2.cvtColor(np.clip(img, 0, 1).astype(np.float32), cv2.COLOR_RGB2LAB)
            ref_lab = cv2.cvtColor(np.clip(self.style_reference, 0, 1).astype(np.float32),
                                   cv2.COLOR_RGB2LAB)
            s_mean, s_std = cv2.meanStdDev(src_lab)
            r_mean, r_std = cv2.meanStdDev(ref_lab)
            s_mean, s_std = s_mean.flatten(), np.maximum(s_std.flatten(), 1e-5)
            r_mean, r_std = r_mean.flatten(), r_std.flatten()
            transferred = ((src_lab - s_mean) / s_std) * r_std + r_mean
            blended_lab = cv2.addWeighted(
                src_lab, 1.0 - p["style_dna_strength"],
                transferred, p["style_dna_strength"], 0
            )
            img = cv2.cvtColor(blended_lab.astype(np.float32), cv2.COLOR_LAB2RGB)

        if p["deblur_strength"] > 0.0:
            kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
            sharpened = cv2.filter2D(img, -1, kernel)
            img = cv2.addWeighted(
                img, 1.0 - p["deblur_strength"], sharpened, p["deblur_strength"], 0
            )

        # EFFECTS
        if p["vignette"] != 0.0:
            h, w = img.shape[:2]
            yy, xx = np.ogrid[0:h, 0:w]
            cx, cy = w / 2.0, h / 2.0
            r = np.sqrt(((xx - cx) / max(cx, 1)) ** 2 + ((yy - cy) / max(cy, 1)) ** 2) / np.sqrt(2.0)
            if p["vignette"] > 0:
                factor = np.clip(1.0 - p["vignette"] * 1.3 * (r ** 2), 0.0, 1.0)
            else:
                factor = 1.0 + abs(p["vignette"]) * 1.3 * (r ** 2)
            img = (img * factor[..., None].astype(np.float32)).astype(np.float32)
        if p["grain"] > 0.0:
            rng = np.random.default_rng(7)
            noise = rng.normal(0.0, p["grain"] * 0.12, (img.shape[0], img.shape[1], 1)).astype(np.float32)
            img = img + noise
        if p["posterize_levels"] >= 2.0:
            levels = max(2.0, round(p["posterize_levels"]))
            img = np.round(np.clip(img, 0, 1) * (levels - 1.0)) / (levels - 1.0)
        if p["sepia"]:
            m = np.array([[0.393, 0.769, 0.189],
                          [0.349, 0.686, 0.168],
                          [0.272, 0.534, 0.131]], dtype=np.float32)
            img = np.dot(np.clip(img, 0, 1), m.T)
        if p["grayscale"]:
            gray = np.dot(np.clip(img, 0, 1)[..., :3], [0.299, 0.587, 0.114])[..., None]
            img = np.repeat(gray, 3, axis=2)
        if p["invert"]:
            img = 1.0 - np.clip(img, 0, 1)

        return np.ascontiguousarray(np.clip(img * 255.0, 0, 255).astype(np.uint8))

    def render_rgba(self, preview_scale=1.0):
        """The finished picture with its clear parts kept (uint8 RGBA)."""
        rgb = self.render(preview_scale)
        if rgb is None:
            return None
        _, alpha = self._composite(preview_scale)
        return straight_rgba(rgb, alpha)

    # ---------------- destructive adjust / filters ----------------
    def filtered(self, rgb, key, amount=1.0):
        img = np.clip(rgb, 0.0, 1.0).astype(np.float32)
        h, w = img.shape[:2]
        u8 = (img * 255.0).astype(np.uint8)

        if key == "gaussian":
            out = cv2.GaussianBlur(img, (0, 0), max(0.3, amount * 8.0))
        elif key == "box":
            k = max(1, int(amount * 15)) | 1
            out = cv2.blur(img, (k, k))
        elif key == "motion":
            k = max(3, int(amount * 40)) | 1
            kernel = np.zeros((k, k), np.float32)
            kernel[k // 2, :] = 1.0 / k
            out = cv2.filter2D(img, -1, kernel)
        elif key == "radial":
            acc = img.copy()
            n = 8
            for i in range(1, n):
                f = 1.0 + amount * 0.4 * i / (n - 1)
                m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), 0.0, f)
                acc += cv2.warpAffine(img, m, (w, h), borderMode=cv2.BORDER_REFLECT)
            out = acc / float(n)
        elif key == "unsharp":
            blur = cv2.GaussianBlur(img, (0, 0), 1.5)
            out = np.clip(img + (img - blur) * amount * 2.5, 0.0, 1.0)
        elif key == "sharpen":
            kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
            out = cv2.filter2D(img, -1, kernel)
        elif key == "noise":
            rng = np.random.default_rng(3)
            out = np.clip(img + rng.normal(0.0, amount * 0.15, img.shape).astype(np.float32), 0.0, 1.0)
        elif key == "median":
            k = max(3, int(amount * 9)) | 1
            out = cv2.medianBlur(u8, k).astype(np.float32) / 255.0
        elif key == "reduce_noise":
            out = cv2.bilateralFilter(img, 7, amount * 75.0 + 5.0, 9.0)
        elif key == "pixelate":
            s = max(2, int(amount * 40))
            small = cv2.resize(img, (max(1, w // s), max(1, h // s)), interpolation=cv2.INTER_AREA)
            out = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
        elif key == "ripple":
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            amp = amount * 20.0
            map_x = xx + amp * np.sin(yy / 12.0)
            map_y = yy + amp * np.cos(xx / 12.0)
            out = cv2.remap(img, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        elif key == "twirl":
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            cx, cy = w / 2.0, h / 2.0
            dx, dy = xx - cx, yy - cy
            r = np.sqrt(dx * dx + dy * dy) + 1e-6
            maxr = min(cx, cy) + 1e-6
            theta = amount * 4.0 * np.clip(1.0 - r / maxr, 0.0, 1.0)
            map_x = cx + dx * np.cos(theta) - dy * np.sin(theta)
            map_y = cy + dx * np.sin(theta) + dy * np.cos(theta)
            out = cv2.remap(img, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        elif key == "emboss":
            kernel = np.array([[-2, -1, 0], [-1, 1, 1], [0, 1, 2]], dtype=np.float32)
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
            out = np.repeat(np.clip(cv2.filter2D(gray, -1, kernel) + 0.5, 0, 1)[..., None], 3, axis=2)
        elif key == "find_edges":
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY)
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            mag = np.clip(np.sqrt(gx * gx + gy * gy), 0, 255) / 255.0
            out = np.repeat(1.0 - mag[..., None], 3, axis=2)
        elif key == "edge_enhance":
            blur = cv2.GaussianBlur(img, (0, 0), 1.2)
            out = np.clip(img + (img - blur) * 1.8, 0.0, 1.0)
        elif key == "high_pass":
            gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
            hp = gray - cv2.GaussianBlur(gray, (0, 0), max(1.0, amount * 6.0)) + 0.5
            out = np.repeat(np.clip(hp, 0, 1)[..., None], 3, axis=2)
        elif key == "oil":
            out = cv2.stylization(u8, sigma_s=max(1.0, amount * 80.0), sigma_r=0.3).astype(np.float32) / 255.0
        elif key == "cartoon":
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY)
            gray = cv2.medianBlur(gray, 5)
            edges = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                          cv2.THRESH_BINARY, 9, 9)
            color = cv2.bilateralFilter(u8, 9, 250, 250)
            cart = cv2.bitwise_and(color, cv2.cvtColor(edges, cv2.COLOR_GRAY2RGB))
            out = cart.astype(np.float32) / 255.0
        elif key == "sketch":
            gray = cv2.cvtColor(u8, cv2.COLOR_RGB2GRAY)
            inv = 255 - cv2.GaussianBlur(gray, (0, 0), max(1.0, amount * 10.0))
            dodge = cv2.divide(gray, 255 - inv, scale=256)
            out = np.repeat((dodge.astype(np.float32) / 255.0)[..., None], 3, axis=2)
        elif key == "glow":
            blur = cv2.GaussianBlur(img, (0, 0), max(2.0, amount * 18.0))
            out = 1.0 - (1.0 - img) * (1.0 - blur * 0.8)
        elif key == "vignette":
            yy, xx = np.ogrid[0:h, 0:w]
            cx, cy = w / 2.0, h / 2.0
            r = np.sqrt(((xx - cx) / max(cx, 1)) ** 2 + ((yy - cy) / max(cy, 1)) ** 2) / np.sqrt(2.0)
            out = img * np.clip(1.0 - amount * 1.3 * (r ** 2), 0, 1)[..., None]
        elif key == "grain":
            rng = np.random.default_rng(11)
            out = np.clip(img + rng.normal(0.0, amount * 0.12, img.shape).astype(np.float32), 0, 1)
        else:
            out = img
        return np.clip(out, 0.0, 1.0).astype(np.float32)

    def adjust_active_layer(self, kind, **kw):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        img = np.clip(layer.rgba[:, :, :3], 0, 1).astype(np.float32)
        if kind == "brightness_contrast":
            b = kw.get("brightness", 0.0)
            c = kw.get("contrast", 0.0)
            img = img + b
            img = (img - 0.5) * max(0.05, 1.0 + c) + 0.5
        elif kind == "hue_sat":
            hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
            hsv[..., 0] = (hsv[..., 0] + kw.get("hue", 0.0)) % 360.0
            hsv[..., 1] = np.clip(hsv[..., 1] * max(0.0, 1.0 + kw.get("sat", 0.0)), 0, 1)
            hsv[..., 2] = np.clip(hsv[..., 2] * max(0.0, 1.0 + kw.get("light", 0.0)), 0, 1)
            img = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
        elif kind == "color_balance":
            img = img.copy()
            img[:, :, 0] = img[:, :, 0] + kw.get("cyan_red", 0.0) * 0.2
            img[:, :, 1] = img[:, :, 1] + kw.get("magenta_green", 0.0) * 0.2
            img[:, :, 2] = img[:, :, 2] + kw.get("yellow_blue", 0.0) * 0.2
        elif kind == "posterize":
            levels = max(2, int(kw.get("levels", 6)))
            img = np.round(img * (levels - 1)) / (levels - 1)
        elif kind == "threshold":
            t = kw.get("level", 0.5)
            gray = np.dot(img, [0.299, 0.587, 0.114])
            img = np.repeat((gray >= t).astype(np.float32)[..., None], 3, axis=2)
        elif kind == "auto_tone" or kind == "auto_contrast":
            img = self._auto_levels(img)
        elif kind == "auto_color":
            for c in range(3):
                ch = img[:, :, c]
                lo, hi = np.percentile(ch, 1.0), np.percentile(ch, 99.0)
                if hi - lo > 1e-4:
                    img[:, :, c] = np.clip((ch - lo) / (hi - lo), 0, 1)
        elif kind == "desaturate":
            gray = np.dot(img, [0.299, 0.587, 0.114])[..., None]
            img = np.repeat(gray, 3, axis=2)
        elif kind == "invert":
            img = 1.0 - img
        elif kind == "sepia":
            m = np.array([[0.393, 0.769, 0.189],
                          [0.349, 0.686, 0.168],
                          [0.272, 0.534, 0.131]], dtype=np.float32)
            img = np.clip(np.dot(img, m.T), 0, 1)
        elif kind == "levels":
            black = kw.get("black", 0.0)
            white = kw.get("white", 1.0)
            if white - black > 1e-3:
                img = np.clip((img - black) / (white - black), 0, 1)
        self._apply_to_active(img)

    # ---------------- image level operations ----------------
    def resize_image(self, w, h):
        for layer in self.layers:
            layer.rgba = cv2.resize(layer.rgba, (w, h), interpolation=cv2.INTER_AREA)
            if layer.mask is not None:
                layer.mask = cv2.resize(layer.mask, (w, h), interpolation=cv2.INTER_LINEAR)
            touch_layer(layer, full=True)
        self.canvas_size = (w, h)
        self.selection = None

    def resize_canvas(self, w, h, anchor="center"):
        cw, ch = self.canvas_size
        if anchor == "top-left":
            ox, oy = 0, 0
        else:
            ox, oy = (w - cw) // 2, (h - ch) // 2
        for layer in self.layers:
            new = np.zeros((h, w, 4), dtype=np.float32)
            sx1, sy1 = max(0, -ox), max(0, -oy)
            dx1, dy1 = max(0, ox), max(0, oy)
            copy_w = min(cw - sx1, w - dx1)
            copy_h = min(ch - sy1, h - dy1)
            if copy_w > 0 and copy_h > 0:
                new[dy1:dy1 + copy_h, dx1:dx1 + copy_w] = \
                    layer.rgba[sy1:sy1 + copy_h, sx1:sx1 + copy_w]
            layer.rgba = new
            if layer.mask is not None:
                nm = np.zeros((h, w), dtype=np.float32)
                if copy_w > 0 and copy_h > 0:
                    nm[dy1:dy1 + copy_h, dx1:dx1 + copy_w] = \
                        layer.mask[sy1:sy1 + copy_h, sx1:sx1 + copy_w]
                layer.mask = nm
            touch_layer(layer, full=True)
        self.canvas_size = (w, h)
        self.selection = None

    def rotate_canvas(self, k):
        """Rotate the whole document by k * 90 degrees."""
        k = k % 4
        if k == 0:
            return
        for layer in self.layers:
            layer.rgba = np.ascontiguousarray(np.rot90(layer.rgba, k))
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(np.rot90(layer.mask, k))
            touch_layer(layer, full=True)
        cw, ch = self.canvas_size
        if k in (1, 3):
            self.canvas_size = (ch, cw)
        if self.selection is not None:
            self.selection = np.ascontiguousarray(np.rot90(self.selection, k))

    def flip_canvas(self, horizontal=True):
        axis = 1 if horizontal else 0
        for layer in self.layers:
            layer.rgba = np.ascontiguousarray(np.flip(layer.rgba, axis))
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(np.flip(layer.mask, axis))
            touch_layer(layer, full=True)
        if self.selection is not None:
            self.selection = np.ascontiguousarray(np.flip(self.selection, axis))

    def trim(self):
        rgb = self.composite_layers(1.0)
        if rgb is None:
            return
        alpha = np.zeros(rgb.shape[:2], np.uint8)
        for layer in self.layers:
            if layer.visible:
                a = layer.rgba[:, :, 3] * layer.opacity
                alpha = np.maximum(alpha, (a > 0.02).astype(np.uint8))
        if alpha.max() == 0:
            return
        ys, xs = np.where(alpha > 0)
        x1, x2 = int(xs.min()), int(xs.max()) + 1
        y1, y2 = int(ys.min()), int(ys.max()) + 1
        for layer in self.layers:
            layer.rgba = np.ascontiguousarray(layer.rgba[y1:y2, x1:x2])
            if layer.mask is not None:
                layer.mask = np.ascontiguousarray(layer.mask[y1:y2, x1:x2])
            touch_layer(layer, full=True)
        self.canvas_size = (x2 - x1, y2 - y1)
        self.selection = None

    def transform_layer(self, scale=1.0, angle=0.0, flip_h=False, flip_v=False):
        layer = self.active_layer()
        if layer is None:
            return
        img = layer.rgba
        h, w = img.shape[:2]
        if flip_h:
            img = np.ascontiguousarray(np.flip(img, 1))
        if flip_v:
            img = np.ascontiguousarray(np.flip(img, 0))
        if scale != 1.0 or angle != 0.0:
            m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, max(0.01, scale))
            img = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
        layer.rgba = img.astype(np.float32)
        if layer.mask is not None and scale == 1.0 and angle == 0.0:
            if flip_h:
                layer.mask = np.ascontiguousarray(np.flip(layer.mask, 1))
            if flip_v:
                layer.mask = np.ascontiguousarray(np.flip(layer.mask, 0))
        touch_layer(layer, full=True)

    # ---------------- selection ----------------
    def _sel_canvas(self):
        cw, ch = self.canvas_size
        return np.zeros((ch, cw), dtype=np.float32), cw, ch

    def select_all(self):
        if self.canvas_size is None:
            return
        mask, cw, ch = self._sel_canvas()
        mask[:] = 1.0
        self.selection = mask

    def clear_selection(self):
        self.selection = None

    def set_rect_selection(self, rect, ellipse=False):
        if self.canvas_size is None:
            return
        mask, cw, ch = self._sel_canvas()
        x1, y1, x2, y2 = rect
        x1, x2 = sorted((max(0, min(cw, int(x1))), max(0, min(cw, int(x2)))))
        y1, y2 = sorted((max(0, min(ch, int(y1))), max(0, min(ch, int(y2)))))
        if x2 - x1 < 1 or y2 - y1 < 1:
            self.selection = mask
            return
        if ellipse:
            cv2.ellipse(mask, ((x1 + x2) // 2, (y1 + y2) // 2),
                        ((x2 - x1) // 2, (y2 - y1) // 2), 0, 0, 360, 1.0, -1)
        else:
            mask[y1:y2, x1:x2] = 1.0
        self.selection = mask

    def set_polygon_selection(self, pts):
        if self.canvas_size is None or len(pts) < 3:
            return
        mask, cw, ch = self._sel_canvas()
        poly = np.array(pts, dtype=np.int32).reshape(-1, 1, 2)
        cv2.fillPoly(mask, [poly], 1.0)
        self.selection = mask

    def set_selection_mask(self, mask):
        self.selection = mask.astype(np.float32)

    def invert_selection(self):
        if self.canvas_size is None:
            return
        if self.selection is None:
            self.selection = np.zeros((self.canvas_size[1], self.canvas_size[0]), np.float32)
        else:
            self.selection = 1.0 - self.selection

    def feather_selection(self, radius):
        if self.selection is None or radius <= 0:
            return
        k = int(radius) * 2 + 1
        self.selection = cv2.GaussianBlur(self.selection, (k, k), 0)

    def grow_selection(self, px):
        if self.selection is None:
            return
        k = np.ones((max(1, int(px) * 2 + 1),) * 2, np.uint8)
        self.selection = cv2.dilate(self.selection, k)

    def magic_wand_selection(self, x, y, tolerance=24):
        comp = self.composite_layers(1.0)
        if comp is None:
            return
        u8 = np.ascontiguousarray((np.clip(comp, 0, 1) * 255).astype(np.uint8))
        h, w = u8.shape[:2]
        x = max(0, min(w - 1, int(x)))
        y = max(0, min(h - 1, int(y)))
        flood = np.zeros((h + 2, w + 2), np.uint8)
        mask = np.zeros((h + 2, w + 2), np.uint8)
        cv2.floodFill(u8, flood, (x, y), (0, 0, 0),
                      loDiff=(tolerance,) * 3, upDiff=(tolerance,) * 3,
                      flags=4 | (255 << 8) | cv2.FLOODFILL_MASK_ONLY)
        sel = flood[1:-1, 1:-1].astype(np.float32)
        self.selection = np.clip(sel, 0.0, 1.0)

    def select_subject(self):
        comp = self.composite_layers(1.0)
        if comp is None:
            return
        u8 = np.ascontiguousarray((np.clip(comp, 0, 1) * 255).astype(np.uint8))
        h, w = u8.shape[:2]
        rect = (int(w * 0.05), int(h * 0.05), int(w * 0.9), int(h * 0.9))
        mask = np.zeros((h, w), np.uint8)
        bgd = np.zeros((1, 65), np.float64)
        fgd = np.zeros((1, 65), np.float64)
        try:
            cv2.grabCut(u8, mask, rect, bgd, fgd, 3, cv2.GC_INIT_WITH_RECT)
            fg = np.where((mask == 2) | (mask == 0), 0.0, 1.0).astype(np.float32)
            self.selection = cv2.GaussianBlur(fg, (5, 5), 0)
        except Exception:
            self.selection = None
            raise

    def selection_bounds(self):
        if self.selection is None:
            return None
        ys, xs = np.where(self.selection > 0.5)
        if len(xs) == 0:
            return None
        return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1

    # ---------------- clipboard, fill, stroke ----------------
    def selection_patch(self):
        """Copy the selected part of the active layer. Returns a dict or None."""
        layer = self.active_layer()
        if layer is None or self.selection is None:
            return None
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            return None
        # Include soft edges, so a feathered selection keeps its fade.
        ys, xs = np.where(sel > 0.002)
        if len(xs) == 0:
            return None
        x1, y1 = int(xs.min()), int(ys.min())
        x2, y2 = int(xs.max()) + 1, int(ys.max()) + 1
        patch = layer.rgba[y1:y2, x1:x2].copy()
        mask = np.clip(sel[y1:y2, x1:x2], 0.0, 1.0)
        if layer.mask is not None:
            mask = mask * layer.mask[y1:y2, x1:x2]
        patch[:, :, 3] *= mask
        return {"rgba": patch.astype(np.float32), "x": x1, "y": y1,
                "name": f"{layer.name} Selection"}

    def clip_alpha_for(self, index):
        """The alpha a clipped layer is limited to, or None when it is free."""
        if index <= 0 or index >= len(self.layers):
            return None
        layer = self.layers[index]
        if not layer.clipped:
            return None
        below = self.layers[index - 1]
        if below.group != layer.group:
            return None
        start = index - 1
        while start > 0 and self.layers[start - 1].group == layer.group:
            start -= 1
        if index == start:
            return None
        if not below.visible or below.opacity <= 0.0:
            return None
        h, w = layer.rgba.shape[:2]
        alpha = below.rgba[:, :, 3]
        if below.mask is not None:
            alpha = alpha * below.mask
        if alpha.shape[:2] != (h, w):
            alpha = cv2.resize(alpha, (w, h), interpolation=cv2.INTER_LINEAR)
        return np.clip(alpha, 0.0, 1.0).astype(np.float32)

    def fill_selection(self, color, opacity=1.0):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            sel = np.ones((h, w), np.float32)
        m = (sel * opacity)[:, :, None]
        col = np.array([color[0] / 255.0, color[1] / 255.0, color[2] / 255.0], np.float32)
        layer.rgba[:, :, :3] = col * m + layer.rgba[:, :, :3] * (1.0 - m)
        layer.rgba[:, :, 3:4] = np.maximum(layer.rgba[:, :, 3:4], m)
        touch_layer(layer, full=True)

    def stroke_selection(self, color, width=3):
        layer = self.active_layer()
        if layer is None or self.canvas_size is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        mask = np.zeros((h, w), np.uint8)
        if self.selection is None:
            mask[:] = 1
        else:
            mask = (self.selection_at(w, h) > 0.5).astype(np.uint8)
        cnts, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        col = (color[0] / 255.0, color[1] / 255.0, color[2] / 255.0, 1.0)
        cv2.drawContours(layer.rgba, cnts, -1, col, max(1, int(width)), cv2.LINE_AA)
        touch_layer(layer, full=True)

    def clear_active_pixels(self):
        layer = self.active_layer()
        if layer is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        if sel is None:
            layer.rgba[:, :, 3] = 0.0
        else:
            layer.rgba[:, :, 3] *= (1.0 - np.clip(sel, 0, 1))
        touch_layer(layer, full=True)

    def content_aware_fill(self):
        layer = self.active_layer()
        if layer is None or self.selection is None or layer.locked:
            return
        h, w = layer.rgba.shape[:2]
        mask = (self.selection_at(w, h) > 0.5).astype(np.uint8) * 255
        if mask.max() == 0:
            return
        u8 = (np.clip(layer.rgba[:, :, :3], 0, 1) * 255).astype(np.uint8)
        fixed = cv2.inpaint(u8, mask, 5, cv2.INPAINT_TELEA)
        new_rgb = fixed.astype(np.float32) / 255.0
        m = (mask > 0)[..., None]
        layer.rgba[:, :, :3] = np.where(m, new_rgb, layer.rgba[:, :, :3])
        layer.rgba[:, :, 3] = np.where(m[..., 0], 1.0, layer.rgba[:, :, 3])
        touch_layer(layer, full=True)

    # ---------------- masks ----------------
    def add_mask_from_selection(self):
        layer = self.active_layer()
        if layer is None or self.canvas_size is None:
            return
        h, w = layer.rgba.shape[:2]
        sel = self.selection_at(w, h)
        layer.mask = np.ones((h, w), np.float32) if sel is None else np.clip(sel, 0, 1)
        touch_layer(layer, full=True)

    def remove_mask(self):
        layer = self.active_layer()
        if layer is not None:
            layer.mask = None
            touch_layer(layer, full=True)

    def apply_mask(self):
        layer = self.active_layer()
        if layer is None or layer.mask is None:
            return
        layer.rgba[:, :, 3] *= np.clip(layer.mask, 0, 1)
        layer.mask = None
        touch_layer(layer, full=True)

    # ---------------- background removal ----------------
    def _clean_alpha(self, alpha, feather=2, shrink=1):
        """Erode the edge, then soften it."""
        a = np.clip(alpha, 0.0, 1.0).astype(np.float32)
        if shrink and shrink > 0:
            s = int(shrink) * 2 + 1
            a = cv2.erode(a, np.ones((s, s), np.uint8))
        if feather and feather > 0:
            k = int(feather) * 2 + 1
            a = cv2.GaussianBlur(a, (k, k), 0)
        return np.clip(a, 0.0, 1.0).astype(np.float32)

    def _removal_source(self, max_side=1400):
        """Small RGB picture (uint8) used to find the background.

        The active layer is used when it covers the picture; else the merge.
        """
        layer = self.active_layer()
        rgb = None
        if layer is not None and layer.rgba is not None:
            alpha = layer.rgba[:, :, 3]
            if alpha.size and float(np.count_nonzero(alpha > 0.02)) / float(alpha.size) > 0.6:
                rgb = layer.rgba[:, :, :3]
        if rgb is None:
            comp = self.composite_layers(1.0)
            if comp is None:
                return None
            rgb = comp
        h, w = rgb.shape[:2]
        scale = min(1.0, float(max_side) / float(max(h, w)))
        if scale < 1.0:
            rgb = cv2.resize(rgb, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                             interpolation=cv2.INTER_AREA)
        return np.ascontiguousarray(np.clip(rgb * 255.0, 0, 255).astype(np.uint8))

    @staticmethod
    def _border_colors(u8):
        """Up to three colors taken from the border of the picture."""
        h, w = u8.shape[:2]
        b = max(1, int(min(h, w) * 0.02))
        strips = (u8[:b, :].reshape(-1, 3), u8[-b:, :].reshape(-1, 3),
                  u8[:, :b].reshape(-1, 3), u8[:, -b:].reshape(-1, 3))
        px = np.concatenate(strips, axis=0).astype(np.float32)
        if px.shape[0] > 4000:
            px = px[::max(1, px.shape[0] // 4000)]
        if px.shape[0] < 8:
            return np.median(px, axis=0, keepdims=True)
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 10, 1.0)
        try:
            _best, labels, centers = cv2.kmeans(px, 3, None, crit, 2, cv2.KMEANS_PP_CENTERS)
            counts = np.bincount(labels.ravel(), minlength=len(centers))
            refs = centers[counts >= max(3, int(len(px) * 0.05))]
        except cv2.error:
            refs = None
        if refs is None or len(refs) == 0:
            refs = np.median(px, axis=0, keepdims=True)
        return np.asarray(refs, dtype=np.float32)

    @staticmethod
    def _border_parts(mask):
        """Keep only the parts of a mask that touch the picture border."""
        m = mask.astype(np.uint8)
        if m.max() == 0:
            return m
        num, labels = cv2.connectedComponents(m, 8)
        if num <= 1:
            return m
        edge = np.unique(np.concatenate([labels[0, :], labels[-1, :],
                                         labels[:, 0], labels[:, -1]]))
        edge = edge[edge != 0]
        if edge.size == 0:
            return np.zeros_like(m)
        return np.isin(labels, edge).astype(np.uint8)

    @classmethod
    def _auto_background_mask(cls, u8):
        """Find the plain background: colors near the border colors, joined to the border."""
        h, w = u8.shape[:2]
        smallest = min(h, w)
        work = u8
        if smallest > 700:
            f = 700.0 / smallest
            work = cv2.resize(u8, (max(1, int(w * f)), max(1, int(h * f))),
                              interpolation=cv2.INTER_AREA)
        refs = cls._border_colors(work)
        f = work.astype(np.float32)
        dist = None
        for ref in refs:
            d = np.sqrt(((f - ref) ** 2).sum(axis=2))
            dist = d if dist is None else np.minimum(dist, d)
        peak = float(dist.max())
        if peak <= 1.0:
            return np.zeros((h, w), np.uint8)
        dn8 = np.ascontiguousarray(np.clip(dist / peak * 255.0, 0, 255).astype(np.uint8))
        try:
            thr, _ = cv2.threshold(dn8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        except cv2.error:
            thr = 40.0
        thr = float(np.clip(thr, 8.0, 150.0))
        bg = (dn8 <= thr).astype(np.uint8)
        if bg.mean() < 0.01 or bg.mean() > 0.99:
            return np.zeros((h, w), np.uint8)
        bg = cls._border_parts(bg)
        if bg.mean() < 0.005:
            return np.zeros((h, w), np.uint8)
        if work is not u8:
            bg = cv2.resize(bg, (w, h), interpolation=cv2.INTER_NEAREST)
        return bg

    def background_alpha_auto(self, feather=2, shrink=1):
        """Find the subject on a plain background. Returns alpha (1 = keep)."""
        u8 = self._removal_source()
        if u8 is None:
            return None
        bg = self._auto_background_mask(u8)
        if bg.max() == 0:
            return None
        return self._clean_alpha(1.0 - bg.astype(np.float32), feather, shrink)

    def background_alpha_color(self, color, tolerance=32, feather=2, shrink=1,
                               everywhere=False):
        """Alpha (1 = keep) that clears every pixel near the given color.

        With everywhere=True the colour goes from the whole picture, not only
        from the parts that touch the border.
        """
        u8 = self._removal_source(1600)
        if u8 is None:
            return None
        target = np.asarray([float(c) for c in color], dtype=np.float32)
        diff = np.sqrt(((u8.astype(np.float32) - target) ** 2).sum(axis=2))
        bg = (diff <= float(max(1, int(tolerance)))).astype(np.uint8)
        if bg.max() == 0:
            return None
        if not everywhere:
            bg = self._border_parts(bg)
            if bg.max() == 0:
                return None
        return self._clean_alpha(1.0 - bg.astype(np.float32), feather, shrink)

    def background_color_at_corner(self):
        """The mean color of the four corners. Used as the color preset."""
        comp = self.composite_layers(1.0)
        if comp is None:
            return None
        h, w = comp.shape[:2]
        patches = (comp[0, 0], comp[0, w - 1], comp[h - 1, 0], comp[h - 1, w - 1])
        mean = np.mean(np.array(patches, dtype=np.float32), axis=0)
        return (int(mean[0] * 255), int(mean[1] * 255), int(mean[2] * 255))

    def apply_background_alpha(self, alpha, bg_color=None):
        """Multiply the active layer alpha by the mask. Also clears color fringes."""
        layer = self.active_layer()
        if layer is None or alpha is None or layer.locked:
            return False
        h, w = layer.rgba.shape[:2]
        a = alpha
        if a.shape[:2] != (h, w):
            interp = cv2.INTER_AREA if a.shape[0] > h else cv2.INTER_LINEAR
            a = cv2.resize(a, (w, h), interpolation=interp)
        a = np.clip(a, 0.0, 1.0).astype(np.float32)
        layer.rgba[:, :, 3] *= a
        if bg_color is not None:
            self._remove_color_fringe(layer, a, bg_color)
        touch_layer(layer, full=True)
        layer._pv_cache = None
        layer._pv_pyramid = None
        self._cached_composite = None
        self._tile_state = None
        return True

    @staticmethod
    def _remove_color_fringe(layer, a, bg_color):
        """Take the background color back out of the soft edge pixels."""
        edge = (a > 0.02) & (a < 0.98)
        if not edge.any():
            return
        c = np.asarray(bg_color, dtype=np.float32) / 255.0
        px = layer.rgba[edge]
        t = a[edge][:, None]
        fixed = (px[:, :3] - (1.0 - t) * c) / np.maximum(t, 0.25)
        px[:, :3] = np.clip(fixed, 0.0, 1.0)
        layer.rgba[edge] = px

    def export_psd(self, path):
        """Save every layer to one PSD file."""
        if not self.layers or self.canvas_size is None:
            return False
        rgb, a = self._composite(1.0)
        if rgb is None:
            return False
        comp = np.dstack([rgb, np.clip(a, 0.0, 1.0)]).astype(np.float32)
        write_psd(path, self.canvas_size, self.layers, comp)
        return True

    # ---------------- project files ----------------
    def save_project(self, path, scene=None, timeline=None):
        meta = {
            "version": PROJECT_VERSION,
            "scene3d": scene,
            "timeline": timeline,
            "canvas": list(self.canvas_size) if self.canvas_size else None,
            "groups": self.groups,
            "layers": [
                {"name": l.name, "visible": bool(l.visible), "opacity": float(l.opacity),
                 "blend": l.blend_mode, "locked": bool(l.locked),
                 "mask": l.mask is not None, "effects": l.effects,
                 "group": l.group, "clipped": bool(l.clipped), "text": l.text_info,
                 "adjust": l.adjust}
                for l in self.layers
            ],
            "params": self.params,
        }
        payload = {"__meta__": np.array(json.dumps(meta))}
        for i, layer in enumerate(self.layers):
            payload[f"rgba_{i}"] = layer.rgba
            payload[f"mask_{i}"] = layer.mask if layer.mask is not None else np.zeros((1, 1), np.float32)
        with omp_support.atomic_binary_file(path) as fh:
            np.savez_compressed(fh, **payload)

    def load_project(self, path):
        data = np.load(path, allow_pickle=False)
        meta = json.loads(str(data["__meta__"]))
        version = int(meta.get("version", 1))
        self.last_scene = meta.get("scene3d")
        self.last_timeline = meta.get("timeline")
        self.canvas_size = tuple(meta["canvas"]) if meta.get("canvas") else None
        self.groups = []
        for grp in meta.get("groups", []) or []:
            if isinstance(grp, dict) and grp.get("name"):
                self.groups.append({"name": str(grp["name"]),
                                    "visible": bool(grp.get("visible", True)),
                                    "opacity": float(grp.get("opacity", 1.0)),
                                    "blend": str(grp.get("blend", "Normal"))})
        self.layers = []
        for i, lm in enumerate(meta["layers"]):
            rgba = data[f"rgba_{i}"].astype(np.float32)
            mask = None
            if lm.get("mask"):
                m = data[f"mask_{i}"].astype(np.float32)
                if m.ndim == 2 and m.shape == rgba.shape[:2]:
                    mask = m
            layer = Layer(lm["name"], rgba, lm.get("visible", True),
                          lm.get("opacity", 1.0), lm.get("blend", "Normal"),
                          mask, lm.get("locked", False), lm.get("effects"))
            if version >= 3:
                gname = lm.get("group")
                layer.group = gname if self.group_info(gname) is not None else None
                layer.clipped = bool(lm.get("clipped", False))
                layer.text_info = lm.get("text")
                layer.adjust = lm.get("adjust")
            self.layers.append(layer)
        for layer in self.layers:
            if layer.effects:
                base = default_effects()
                for key, val in layer.effects.items():
                    if key in base and isinstance(val, dict):
                        base[key].update(val)
                layer.effects = base
        p = dict(DEFAULT_PARAMS)
        p.update({k: v for k, v in meta.get("params", {}).items() if k in DEFAULT_PARAMS})
        self.params = p
        self.active_layer_idx = 0
        self.selection = None

use_live_globals(globals())
