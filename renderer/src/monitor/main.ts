/** Live 3D playback monitor for studio, Logic Pro grid, and WalkMix views. */

import * as THREE from "three";
import { OBJLoader } from "three/examples/jsm/loaders/OBJLoader.js";
import type { ViewPreset } from "../shared/api";
import type { LayerBand } from "../shared/spatial";
import { placeHead, silhouette } from "../shared/listener";
import { createMonitorCamera } from "./camera";
import { createObjectsLayer } from "./objects";
import type { LiveObj, LiveSpeaker, MonitorMode, MonitorOptions, MonitorStyle } from "./protocol";
import { buildRendererRoom, buildWalkMixDome, HALF, LOGIC_HALF, SPHERE_RADIUS } from "./room";
import { createSpeakersLayer } from "./speakers";

const STUDIO_EAR_HEIGHT = 0.5;

let currentStyle: MonitorStyle = "person";
let activeMode: MonitorMode = "room";
let showLabels = true;
let showDrop = false;
let showSpeakers = false;
let layerVisible: Record<LayerBand, boolean> = { upper: true, middle: true, lower: true };

function isLogicRoom(): boolean {
	return currentStyle === "logic" && activeMode === "room";
}

function activeHalf(): { x: number; y: number; z: number } {
	return isLogicRoom() ? LOGIC_HALF : HALF;
}

function roomToScene([x, y, z]: [number, number, number]): [number, number, number] {
	const h = activeHalf();
	const base = activeMode === "room" && currentStyle === "person" ? STUDIO_EAR_HEIGHT : 0.06;
	const top = 2 * h.y * 0.94 + 0.06;
	return [
		(2 * x - 1) * h.x * 0.94,
		-h.y + base + z * (top - base),
		(2 * y - 1) * h.z * 0.94,
	];
}

function sphericalToScene([sx, sy, sz]: [number, number, number]): [number, number, number] {
	return [
		sx * SPHERE_RADIUS,
		(sz - 0.2) * SPHERE_RADIUS * 1.15 - 0.1,
		-sy * SPHERE_RADIUS,
	];
}

function projectSpeaker([left, depth, height]: [number, number, number]): [number, number, number] {
	return activeMode === "spherical"
		? sphericalToScene([left, depth, height])
		: roomToScene([left, depth, Math.max(0, height)]);
}

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setClearColor(0x1a191d, 1);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.setSize(window.innerWidth, window.innerHeight);
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x1a191d);

// Studio lighting matching SceneKit Blinn shading
scene.add(new THREE.AmbientLight(0xffffff, 0.55));
const keyLight = new THREE.DirectionalLight(0xffffff, 1.05);
keyLight.position.set(-2.5, 4.0, 3.5);
scene.add(keyLight);
const fillLight = new THREE.DirectionalLight(0xc8d8ea, 0.45);
fillLight.position.set(2.8, 2.0, -2.5);
scene.add(fillLight);

const { group: roomGroup, outline: roomOutline, setStyle: styleRoom } = buildRendererRoom();
scene.add(roomGroup);

const domeGroup = buildWalkMixDome();
scene.add(domeGroup);

function positionHead(pivot: THREE.Group): void {
	if (activeMode === "spherical") {
		pivot.position.set(0, -0.58, 0);
	} else {
		pivot.position.set(0, -activeHalf().y, 0);
	}
}

// Keep the silhouette visible until the packaged listener mesh has loaded.
const headMat = new THREE.MeshLambertMaterial({ color: 0x526e8c, side: THREE.DoubleSide });

function styleHead(head: THREE.Object3D): void {
	head.traverse((child) => {
		if (child instanceof THREE.Mesh) child.material = headMat;
	});
}

const fallbackHead = silhouette();
styleHead(fallbackHead);
let activeHead = placeHead(fallbackHead, () => 0.72);
positionHead(activeHead);
scene.add(activeHead);

// The monitor is opened as a local file in Qt WebEngine, where Fetch cannot read the OBJ.
const headRequest = new XMLHttpRequest();
headRequest.open("GET", "./FBHead.obj");
headRequest.addEventListener("load", () => {
	if (headRequest.status !== 0 && headRequest.status !== 200) return;
	const model = new OBJLoader().parse(headRequest.responseText);
	styleHead(model);
	model.rotation.y = Math.PI;
	const pivot = placeHead(model, (size) => 0.72 / size);
	positionHead(pivot);
	pivot.visible = activeHead.visible;
	scene.remove(activeHead);
	activeHead = pivot;
	scene.add(activeHead);
	markDirty();
});
headRequest.send();

// Render on demand: telemetry, camera moves and style changes set the flag, and
// a paused monitor with a settled camera costs no GPU frames at all.
let needsRender = true;
let rafId: number | null = null;
function scheduleFrame(): void {
	if (rafId === null) {
		rafId = requestAnimationFrame(animate);
	}
}
function markDirty(): void {
	needsRender = true;
	scheduleFrame();
}

const camera = createMonitorCamera(renderer, markDirty);
const speakersLayer = createSpeakersLayer(scene, markDirty);
const objectsLayer = createObjectsLayer(scene, markDirty);

function refreshObjects(objects: LiveObj[] | null = null): void {
	objectsLayer.update(objects, {
		mode: activeMode,
		isLogic: isLogicRoom(),
		half: activeHalf(),
		showLabels,
		showDrop,
		roomToScene,
	});
}

function setSpeakers(speakers: LiveSpeaker[]): void {
	speakersLayer.setSpeakers(
		speakers,
		activeMode,
		projectSpeaker,
		showSpeakers,
		showLabels,
		isLogicRoom(),
		layerVisible,
	);
}

function updateFrame(objects: LiveObj[], chLevels: number[]): void {
	speakersLayer.updateLevels(chLevels, activeMode);
	refreshObjects(objects);
}

function setSelectedObject(id: number | null): void {
	objectsLayer.setSelectedObject(id);
	refreshObjects();
}

function setView(preset: ViewPreset): void {
	camera.setView(preset, activeMode, isLogicRoom());
}

function setOptions(opts: Partial<MonitorOptions>): void {
	if (opts.showLabels !== undefined) showLabels = opts.showLabels;
	if (opts.showDrop !== undefined) showDrop = opts.showDrop;
	if (opts.showSpeakers !== undefined) showSpeakers = opts.showSpeakers;
	speakersLayer.syncVisibility(activeMode, showSpeakers, showLabels, isLogicRoom(), layerVisible);
	refreshObjects();
}

function syncRoomStyle(): void {
	const isLogic = isLogicRoom();
	const bgHex = isLogic ? 0x161e29 : 0x1a191d;
	(scene.background as THREE.Color).setHex(bgHex);
	renderer.setClearColor(bgHex, 1);
	headMat.color.setHex(isLogic ? 0x627789 : activeMode === "spherical" ? 0x526e8c : 0xb4b8bf);

	styleRoom(isLogic, currentStyle === "room");
	positionHead(activeHead);
	markDirty();
	activeHead.visible = activeMode === "spherical" || currentStyle !== "room";
}

function setMode(mode: MonitorMode): void {
	const previousMode = activeMode;
	const wasLogic = isLogicRoom();
	activeMode = mode;
	roomGroup.visible = mode === "room";
	domeGroup.visible = mode === "spherical";
	syncRoomStyle();
	camera.syncViewDistance(previousMode, wasLogic, activeMode, isLogicRoom());
	speakersLayer.syncVisibility(activeMode, showSpeakers, showLabels, isLogicRoom(), layerVisible);
	refreshObjects();
}

function setStyle(style: MonitorStyle): void {
	const wasLogic = isLogicRoom();
	currentStyle = style;
	syncRoomStyle();
	camera.syncViewDistance(activeMode, wasLogic, activeMode, isLogicRoom());
	speakersLayer.reposition(projectSpeaker);
	speakersLayer.syncVisibility(activeMode, showSpeakers, showLabels, isLogicRoom(), layerVisible);
	refreshObjects();
}

function setLayers(upper: boolean, middle: boolean, lower: boolean): void {
	layerVisible = { upper, middle, lower };
	speakersLayer.syncVisibility(activeMode, showSpeakers, showLabels, isLogicRoom(), layerVisible);
}

window.addEventListener("resize", () => camera.handleResize(activeMode, isLogicRoom()));

let lastTs = performance.now();
const roomEye = new THREE.Vector3();
function animate(now: number): void {
	rafId = null;
	const dt = Math.min(0.05, (now - lastTs) / 1000);
	lastTs = now;
	const animatingCam = camera.stepAnimation(dt);
	if (animatingCam) needsRender = true;
	const moved = camera.controls.update();
	if (moved) needsRender = true;
	if (activeMode === "room") {
		roomOutline.update(roomGroup.worldToLocal(roomEye.copy(camera.cam.position)), isLogicRoom());
	}
	if (needsRender) {
		needsRender = false;
		objectsLayer.updateSelectionHalo(camera.cam.quaternion);
		objectsLayer.positionLabels(camera.cam.quaternion, activeMode);
		renderer.render(scene, camera.cam);
	}
	if (animatingCam || moved || needsRender) {
		scheduleFrame();
	}
}

syncRoomStyle();
markDirty();
void renderer.compileAsync(scene, camera.cam).then(markDirty).catch(() => {});

window.liveMonitor = {
	setSpeakers,
	updateFrame,
	setView,
	setOptions,
	setStyle,
	setSelectedObject,
	setMode,
	setLayers,
};
