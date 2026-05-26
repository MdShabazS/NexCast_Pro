"""
NexCast Pro — display.py
Standalone pygame projection window.
Called by server.py as a subprocess.

Usage:
    python display.py <img1.png> [img2.png ...]
"""
import sys, os, time

def show(image_paths):
    if not image_paths:
        print('[Display] No images provided', flush=True)
        return

    os.environ['SDL_VIDEO_WINDOW_POS'] = '0,50'
    os.environ['SDL_VIDEO_CENTERED']   = '0'

    import pygame
    from PIL import Image as PILImage

    pygame.init()
    pygame.font.init()

    info  = pygame.display.Info()
    SW    = min(1366, info.current_w)
    SH    = min(768,  info.current_h - 80)

    screen = pygame.display.set_mode((SW, SH), pygame.RESIZABLE)
    pygame.display.set_caption('NexCast Pro')

    # Force to front on Windows
    try:
        import ctypes
        wm   = pygame.display.get_wm_info()
        hwnd = wm.get('window', 0)
        if hwnd:
            u32 = ctypes.windll.user32
            u32.SetWindowPos(hwnd, 0, 0, 50, SW, SH, 0x0040)
            u32.SetForegroundWindow(hwnd)
            u32.BringWindowToTop(hwnd)
            u32.ShowWindow(hwnd, 9)
            print(f'[Display] Window forced to front hwnd={hwnd}', flush=True)
    except Exception as e:
        print(f'[Display] ctypes: {e}', flush=True)

    # Load images
    surfaces = []
    labels   = []
    for path in image_paths:
        lbl = os.path.basename(path).replace('zone_','').replace('_calibrated','').replace('.png','').upper()
        try:
            pil  = PILImage.open(path).convert('RGB')
            pil  = pil.resize((SW, SH), PILImage.LANCZOS)
            surf = pygame.image.fromstring(pil.tobytes(), (SW, SH), 'RGB')
            surfaces.append(surf)
            labels.append(lbl)
            print(f'[Display] Loaded zone {lbl}', flush=True)
        except Exception as e:
            print(f'[Display] Load error: {e}', flush=True)

    if not surfaces:
        screen.fill((20, 0, 0))
        f = pygame.font.SysFont('Arial', 36, bold=True)
        t = f.render('No zone images found', True, (255, 80, 80))
        screen.blit(t, (SW//2 - t.get_width()//2, SH//2))
        pygame.display.flip()
        time.sleep(3)
        pygame.quit()
        return

    font_hud = pygame.font.SysFont('Arial', 22, bold=True)
    idx      = 0
    hud      = True
    running  = True
    clock    = pygame.time.Clock()

    print(f'[Display] Running — {len(surfaces)} zones loaded. ESC=quit H=hud F=full arrows=switch', flush=True)

    while running:
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN:
                if ev.key == pygame.K_ESCAPE: running = False
                elif ev.key in (pygame.K_RIGHT, pygame.K_n): idx=(idx+1)%len(surfaces)
                elif ev.key in (pygame.K_LEFT,  pygame.K_p): idx=(idx-1)%len(surfaces)
                elif ev.key == pygame.K_h: hud = not hud
                elif ev.key == pygame.K_f: pygame.display.toggle_fullscreen()
                elif pygame.K_1 <= ev.key <= pygame.K_9:
                    ni = ev.key - pygame.K_1
                    if ni < len(surfaces): idx = ni

        cur_w, cur_h = screen.get_size()
        screen.fill((0, 0, 0))

        surf = surfaces[idx]
        if surf.get_size() != (cur_w, cur_h):
            surf = pygame.transform.smoothscale(surf, (cur_w, cur_h))
        screen.blit(surf, (0, 0))

        if hud:
            hud_str  = f'NexCast Pro  |  Zone {labels[idx]} ({idx+1}/{len(surfaces)})  |  Arrows=Switch  H=Hide  F=Full  ESC=Exit'
            hud_surf = font_hud.render(hud_str, True, (255, 220, 0))
            pygame.draw.rect(screen, (0, 0, 0), (0, 0, cur_w, 40))
            screen.blit(hud_surf, (10, 9))

        pygame.display.flip()
        clock.tick(60)

    pygame.quit()
    print('[Display] Closed', flush=True)

if __name__ == '__main__':
    paths = [p for p in sys.argv[1:] if os.path.exists(p)]
    if not paths:
        print(f'No valid image files. Got: {sys.argv[1:]}')
        sys.exit(1)
    show(paths)
