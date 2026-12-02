import * as THREE from './three-0.160.0.module.min.js';

var root = document.getElementById('dgaiRoot');
var orb = document.getElementById('dgaiOrb');
var welcomeSlot = document.getElementById('dgaiOrbWelcome');
var headerSlot = document.getElementById('dgaiOrbHeader');
var fallback = orb ? orb.querySelector('.dgai-orb__fallback') : null;

if (root && orb && welcomeSlot && headerSlot) {
    var reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    var visible = true;
    var pageVisible = !document.hidden;
    var thinking = false;
    var pointerX = 0;
    var pointerY = 0;
    var frame = 0;
    var lastFrameTime = 0;
    var disposed = false;
    var renderer = null;
    var geometry = null;
    var material = null;
    var scene = null;
    var camera = null;
    var mesh = null;
    var uniforms = null;
    var resizeObserver = null;

    var vertexShader = [
        'uniform float uTime;',
        'uniform float uThinking;',
        'uniform vec2 uPointer;',
        'varying vec3 vNormal;',
        'varying vec3 vViewPosition;',
        'varying vec3 vPosition;',
        'void main() {',
        '  vec3 p = position;',
        '  float speed = mix(0.32, 1.05, uThinking);',
        '  float t = uTime * speed;',
        '  float wave = sin(p.x * 3.2 + t) * sin(p.y * 3.7 - t * 0.82);',
        '  wave += cos(p.z * 4.1 + t * 0.64) * sin((p.x + p.y) * 2.4 - t * 0.52);',
        '  p += normal * wave * 0.035;',
        '  vec4 viewPosition = modelViewMatrix * vec4(p, 1.0);',
        '  gl_Position = projectionMatrix * viewPosition;',
        '  vNormal = normalize(normalMatrix * normal);',
        '  vViewPosition = -viewPosition.xyz;',
        '  vPosition = p;',
        '}'
    ].join('\n');

    var fragmentShader = [
        'uniform float uTime;',
        'uniform float uThinking;',
        'varying vec3 vNormal;',
        'varying vec3 vViewPosition;',
        'varying vec3 vPosition;',
        'void main() {',
        '  vec3 normal = normalize(vNormal);',
        '  vec3 viewDirection = normalize(vViewPosition);',
        '  float fresnel = pow(1.0 - max(dot(normal, viewDirection), 0.0), 2.1);',
        '  float drift = uTime * mix(0.12, 0.42, uThinking) + vPosition.y * 2.2;',
        '  vec3 blue = vec3(0.48, 0.75, 1.0);',
        '  vec3 lilac = vec3(0.78, 0.62, 1.0);',
        '  vec3 mint = vec3(0.42, 0.91, 0.76);',
        '  vec3 pearl = vec3(0.96, 0.98, 1.0);',
        '  float blendA = 0.5 + 0.5 * sin(drift);',
        '  float blendB = 0.5 + 0.5 * sin(drift + 2.2);',
        '  vec3 color = mix(blue, lilac, blendA);',
        '  color = mix(color, mint, blendB * 0.58);',
        '  float highlight = pow(max(dot(reflect(-viewDirection, normal), normalize(vec3(-0.45, 0.72, 0.88))), 0.0), 28.0);',
        '  float innerGlow = 0.1 + 0.12 * (0.5 + 0.5 * sin(drift * 0.7));',
        '  color = mix(color, pearl, innerGlow + fresnel * 0.42);',
        '  color += vec3(0.42, 0.52, 0.72) * highlight * 0.72;',
        '  color = min(color * (1.0 + uThinking * 0.16), vec3(1.0));',
        '  float alpha = 0.88 + fresnel * 0.12;',
        '  gl_FragColor = vec4(color, alpha);',
        '}'
    ].join('\n');

    function moveOrb(hasMessages) {
        var target = hasMessages ? headerSlot : welcomeSlot;
        if (orb.parentNode !== target) {
            target.appendChild(orb);
        }
        resizeRenderer();
        renderOnce();
    }

    function resizeRenderer() {
        if (!renderer || !orb) {
            return;
        }
        var width = Math.max(1, Math.round(orb.clientWidth));
        var height = Math.max(1, Math.round(orb.clientHeight));
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(width, height, false);
        if (camera) {
            camera.aspect = width / height;
            camera.updateProjectionMatrix();
        }
        renderOnce();
    }

    function draw(time) {
        if (!renderer || !scene || !camera || disposed) {
            return;
        }
        if (mesh) {
            mesh.rotation.y = pointerX * 0.14 + Math.sin(time * 0.00017) * 0.07;
            mesh.rotation.x = -pointerY * 0.1 + Math.sin(time * 0.00013) * 0.035;
        }
        if (uniforms) {
            uniforms.uTime.value = reducedMotion.matches ? 0.5 : time * 0.001;
            uniforms.uThinking.value = thinking ? 1 : 0;
            uniforms.uPointer.value.set(pointerX, pointerY);
        }
        renderer.render(scene, camera);
    }

    function renderOnce() {
        if (!visible || !pageVisible) {
            return;
        }
        draw(performance.now());
    }

    function animate(time) {
        frame = 0;
        if (disposed || reducedMotion.matches || !visible || !pageVisible) {
            return;
        }
        if (time - lastFrameTime >= 1000 / 30) {
            lastFrameTime = time;
            draw(time);
        }
        frame = window.requestAnimationFrame(animate);
    }

    function updateAnimation() {
        if (frame) {
            window.cancelAnimationFrame(frame);
            frame = 0;
        }
        if (fallback) {
            orb.classList.toggle('is-paused', !visible || !pageVisible || reducedMotion.matches);
        }
        if (reducedMotion.matches || !visible || !pageVisible || disposed) {
            renderOnce();
            return;
        }
        if (!frame) {
            frame = window.requestAnimationFrame(animate);
        }
    }

    function setVisibility(isVisible) {
        visible = isVisible;
        updateAnimation();
    }

    function onPointerMove(event) {
        var bounds = orb.getBoundingClientRect();
        if (!bounds.width || !bounds.height) {
            return;
        }
        pointerX = Math.max(-1, Math.min(1, (event.clientX - (bounds.left + bounds.width / 2)) / (bounds.width / 2)));
        pointerY = Math.max(-1, Math.min(1, (event.clientY - (bounds.top + bounds.height / 2)) / (bounds.height / 2)));
    }

    function onMotionChange() {
        updateAnimation();
    }

    function onChatState(event) {
        moveOrb(Boolean(event.detail && event.detail.hasMessages));
        updateAnimation();
    }

    function onThinking(event) {
        thinking = Boolean(event.detail && event.detail.thinking);
        if (uniforms) {
            uniforms.uThinking.value = thinking ? 1 : 0;
        }
        renderOnce();
    }

    function cleanup() {
        if (disposed) {
            return;
        }
        disposed = true;
        if (frame) {
            window.cancelAnimationFrame(frame);
            frame = 0;
        }
        if (resizeObserver) {
            resizeObserver.disconnect();
        }
        if (intersectionObserver) {
            intersectionObserver.disconnect();
        }
        document.removeEventListener('visibilitychange', onVisibilityChange);
        window.removeEventListener('resize', resizeRenderer);
        window.removeEventListener('pointermove', onPointerMove);
        window.removeEventListener('pagehide', cleanup);
        window.removeEventListener('dgai:chat-state', onChatState);
        window.removeEventListener('dgai:thinking', onThinking);
        reducedMotion.removeEventListener('change', onMotionChange);
        if (geometry) {
            geometry.dispose();
        }
        if (material) {
            material.dispose();
        }
        if (renderer) {
            renderer.dispose();
            renderer.domElement.remove();
        }
    }

    function onVisibilityChange() {
        pageVisible = !document.hidden;
        updateAnimation();
    }

    var intersectionObserver = null;
    try {
        renderer = new THREE.WebGLRenderer({
            alpha: true,
            antialias: true,
            powerPreference: 'low-power'
        });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setClearColor(0x000000, 0);
        renderer.outputColorSpace = THREE.SRGBColorSpace;
        renderer.domElement.setAttribute('aria-hidden', 'true');
        renderer.domElement.setAttribute('role', 'presentation');

        scene = new THREE.Scene();
        camera = new THREE.PerspectiveCamera(35, 1, 0.1, 20);
        camera.position.z = 3.7;
        geometry = new THREE.SphereGeometry(1, 96, 72);
        uniforms = {
            uTime: { value: 0 },
            uThinking: { value: 0 },
            uPointer: { value: new THREE.Vector2(0, 0) }
        };
        material = new THREE.ShaderMaterial({
            uniforms: uniforms,
            vertexShader: vertexShader,
            fragmentShader: fragmentShader,
            transparent: true,
            depthWrite: false,
            side: THREE.FrontSide,
            toneMapped: false
        });
        mesh = new THREE.Mesh(geometry, material);
        scene.add(mesh);
        orb.appendChild(renderer.domElement);
        if (fallback) {
            fallback.hidden = true;
        }
        resizeRenderer();

        if ('IntersectionObserver' in window) {
            intersectionObserver = new IntersectionObserver(function (entries) {
                if (entries.length) {
                    setVisibility(entries[0].isIntersecting);
                }
            }, { threshold: 0.01 });
            intersectionObserver.observe(orb);
        } else {
            visible = true;
        }
        if ('ResizeObserver' in window) {
            resizeObserver = new ResizeObserver(resizeRenderer);
            resizeObserver.observe(orb);
        } else {
            window.addEventListener('resize', resizeRenderer);
        }
        document.addEventListener('visibilitychange', onVisibilityChange);
        window.addEventListener('pointermove', onPointerMove, { passive: true });
        window.addEventListener('pagehide', cleanup);
        window.addEventListener('dgai:chat-state', onChatState);
        window.addEventListener('dgai:thinking', onThinking);
        reducedMotion.addEventListener('change', onMotionChange);
        moveOrb(root.classList.contains('has-messages'));
        thinking = root.classList.contains('is-thinking');
        updateAnimation();
    } catch (error) {
        if (geometry) {
            geometry.dispose();
        }
        if (material) {
            material.dispose();
        }
        if (renderer) {
            renderer.dispose();
            renderer.domElement.remove();
        }
        if (fallback) {
            fallback.hidden = false;
        }
        if (window.console && typeof window.console.warn === 'function') {
            window.console.warn('Digi AI orb is using its CSS fallback.', error);
        }
    }
}
