/** Camera presets, distance fitting, and smooth transitions for the live monitor. */

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { ViewPreset } from "../shared/api";
import type { MonitorMode } from "./protocol";
import { HALF, LOGIC_HALF } from "./room";

export const VIEW_TARGET = new THREE.Vector3(0, -0.1, 0);
const STUDIO_VIEW_DISTANCE = 6.8;

export interface MonitorCamera {
	cam: THREE.PerspectiveCamera;
	controls: OrbitControls;
	setView: (preset: ViewPreset, mode: MonitorMode, isLogic: boolean) => void;
	syncViewDistance: (
		previousMode: MonitorMode,
		previousLogic: boolean,
		mode: MonitorMode,
		isLogic: boolean,
	) => void;
	stepAnimation: (dt: number) => boolean;
	handleResize: (mode: MonitorMode, isLogic: boolean) => void;
}

export function createMonitorCamera(
	renderer: THREE.WebGLRenderer,
	markDirty: () => void,
): MonitorCamera {
	const cam = new THREE.PerspectiveCamera(36, window.innerWidth / window.innerHeight, 0.1, 100);
	const controls = new OrbitControls(cam, renderer.domElement);
	controls.enableDamping = true;
	controls.dampingFactor = 0.08;
	controls.target.copy(VIEW_TARGET);

	function viewDistance(
		mode: MonitorMode,
		logic: boolean,
		direction: THREE.Vector3,
		up: THREE.Vector3,
		aspect = cam.aspect,
	): number {
		if (mode === "spherical") return STUDIO_VIEW_DISTANCE;
		const half = logic ? LOGIC_HALF : HALF;
		const right = new THREE.Vector3().crossVectors(up, direction).normalize();
		const vertical = new THREE.Vector3().crossVectors(direction, right);
		const halfHeight = Math.tan(THREE.MathUtils.degToRad(cam.fov / 2)) * 0.9;
		const corner = new THREE.Vector3();
		let distance = logic ? 8.2 : STUDIO_VIEW_DISTANCE;
		// Keep each corner within both sides of the perspective frustum.
		for (const x of [-half.x, half.x]) {
			for (const y of [-half.y, half.y]) {
				for (const z of [-half.z, half.z]) {
					corner.set(x, y, z).sub(VIEW_TARGET);
					const depth = corner.dot(direction);
					const horizontal = Math.abs(corner.dot(right)) / (halfHeight * aspect);
					const height = Math.abs(corner.dot(vertical)) / halfHeight;
					distance = Math.max(distance, depth + horizontal, depth + height);
				}
			}
		}
		return distance;
	}

	function viewCameraPos(
		preset: ViewPreset,
		mode: MonitorMode,
		isLogic: boolean,
	): { pos: THREE.Vector3; up: THREE.Vector3 } {
		const deg = (d: number) => (d * Math.PI) / 180;
		const map: Record<string, { yaw: number; pitch: number; up: THREE.Vector3 }> = {
			iso: { yaw: deg(-45), pitch: deg(18), up: new THREE.Vector3(0, 1, 0) },
			angle: { yaw: deg(-45), pitch: deg(18), up: new THREE.Vector3(0, 1, 0) },
			top: { yaw: 0, pitch: deg(86), up: new THREE.Vector3(0, 0, -1) },
			front: { yaw: 0, pitch: deg(10), up: new THREE.Vector3(0, 1, 0) },
			back: { yaw: Math.PI, pitch: deg(10), up: new THREE.Vector3(0, 1, 0) },
			left: { yaw: -Math.PI / 2, pitch: deg(10), up: new THREE.Vector3(0, 1, 0) },
			right: { yaw: Math.PI / 2, pitch: deg(10), up: new THREE.Vector3(0, 1, 0) },
		};
		const v = map[preset] ?? map.iso;
		const cp = Math.cos(v.pitch);
		const direction = new THREE.Vector3(
			Math.sin(v.yaw) * cp,
			Math.sin(v.pitch),
			Math.cos(v.yaw) * cp,
		);
		const dist = viewDistance(mode, isLogic, direction, v.up);
		const pos = direction.multiplyScalar(dist).add(VIEW_TARGET);
		return { pos, up: v.up };
	}

	const initView = viewCameraPos("iso", "room", false);
	cam.position.copy(initView.pos);
	cam.up.copy(initView.up);
	controls.update();

	let camAnim: {
		startPos: THREE.Vector3;
		endPos: THREE.Vector3;
		startUp: THREE.Vector3;
		endUp: THREE.Vector3;
		t: number;
	} | null = null;

	controls.addEventListener("start", () => {
		camAnim = null;
	});
	controls.addEventListener("change", markDirty);

	function scaleView(scaleFor: (direction: THREE.Vector3, up: THREE.Vector3) => number): void {
		const scale = (position: THREE.Vector3, target: THREE.Vector3, up: THREE.Vector3) => {
			position.sub(target);
			position.multiplyScalar(scaleFor(position.clone().normalize(), up)).add(target);
		};
		scale(cam.position, controls.target, cam.up);
		if (camAnim) {
			scale(camAnim.startPos, controls.target, camAnim.startUp);
			scale(camAnim.endPos, VIEW_TARGET, camAnim.endUp);
		}
		controls.update();
	}

	function setView(preset: ViewPreset, mode: MonitorMode, isLogic: boolean): void {
		const target = viewCameraPos(preset, mode, isLogic);
		camAnim = {
			startPos: cam.position.clone(),
			endPos: target.pos,
			startUp: cam.up.clone(),
			endUp: target.up,
			t: 0,
		};
		markDirty();
	}

	function syncViewDistance(
		previousMode: MonitorMode,
		previousLogic: boolean,
		mode: MonitorMode,
		isLogic: boolean,
	): void {
		if (mode === previousMode && isLogic === previousLogic) return;
		scaleView(
			(direction, up) =>
				viewDistance(mode, isLogic, direction, up)
				/ viewDistance(previousMode, previousLogic, direction, up),
		);
		markDirty();
	}

	function stepAnimation(dt: number): boolean {
		if (!camAnim) return false;
		camAnim.t = Math.min(1, camAnim.t + dt * 4.5);
		const ease = 1 - (1 - camAnim.t) ** 3;
		cam.position.lerpVectors(camAnim.startPos, camAnim.endPos, ease);
		cam.up.lerpVectors(camAnim.startUp, camAnim.endUp, ease).normalize();
		controls.target.copy(VIEW_TARGET);
		if (camAnim.t >= 1) camAnim = null;
		return true;
	}

	function handleResize(mode: MonitorMode, isLogic: boolean): void {
		const w = window.innerWidth;
		const h = window.innerHeight;
		const previousAspect = cam.aspect;
		cam.aspect = w / h;
		cam.updateProjectionMatrix();
		renderer.setSize(w, h);
		if (mode === "room") {
			scaleView(
				(direction, up) =>
					viewDistance(mode, isLogic, direction, up)
					/ viewDistance(mode, isLogic, direction, up, previousAspect),
			);
		}
		markDirty();
	}

	return { cam, controls, setView, syncViewDistance, stepAnimation, handleResize };
}
