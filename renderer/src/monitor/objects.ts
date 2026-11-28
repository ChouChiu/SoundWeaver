/** Pooled audio-object spheres, size halos, drop lines, and selection ring. */

import * as THREE from "three";
import { dbToNorm, makeTextSprite, makeTextTexture, RAINBOW } from "../shared/spatial";
import type { LiveObj, MonitorMode } from "./protocol";

const OBJECT_RADIUS = 0.09;
const LOGIC_OBJECT_RADIUS = 0.073;
const SIZE_HALO_RADIUS_GAIN = 3;
const STUDIO_SIGNAL_FLOOR_DB = -90;
const SELECTION_RADIUS = 0.132;
const ROOM_CLEARANCE = 0.004;
const SELECTED_OBJECT_COLOR = new THREE.Color(0xe0fbff);
const STUDIO_SELECTED_COLOR = new THREE.Color(0x56acff);
const STUDIO_IDLE_COLOR = new THREE.Color(0x89939d);
const STUDIO_QUIET_COLOR = new THREE.Color(0x21704c);
const STUDIO_LOUD_COLOR = new THREE.Color(0x24c775);
const studioSignalColor = new THREE.Color();
const LOGIC_OBJECT_COLOR = new THREE.Color(0x2965a6);
const LOGIC_RIM_COLOR = new THREE.Color(0x539beb);

interface ObjNode {
	sphere: THREE.Mesh<THREE.SphereGeometry, THREE.Material>;
	studioMaterial: THREE.MeshPhongMaterial;
	sizeHalo: THREE.Sprite;
	label: THREE.Sprite;
	labelMap: THREE.Texture | null;
	compactLabelMap: THREE.CanvasTexture;
	drop: THREE.Line;
	ring: THREE.Mesh;
	color: THREE.Color;
}

const studioObjectGeometry = new THREE.SphereGeometry(OBJECT_RADIUS, 28, 28);
const studioIdleMaterial = new THREE.MeshBasicMaterial({
	color: STUDIO_IDLE_COLOR,
	transparent: true,
	opacity: 0.27,
	depthWrite: false,
});
const logicObjectGeometry = new THREE.SphereGeometry(LOGIC_OBJECT_RADIUS, 28, 28);
const logicObjectMaterial = new THREE.ShaderMaterial({
	transparent: true,
	uniforms: {
		coreColor: { value: LOGIC_OBJECT_COLOR },
		rimColor: { value: LOGIC_RIM_COLOR },
	},
	vertexShader: `
		varying vec3 viewNormal;
		varying vec3 toCamera;

		void main() {
			vec4 viewPosition = modelViewMatrix * vec4(position, 1.0);
			viewNormal = normalMatrix * normal;
			toCamera = -viewPosition.xyz;
			gl_Position = projectionMatrix * viewPosition;
		}
	`,
	fragmentShader: `
		uniform vec3 coreColor;
		uniform vec3 rimColor;
		varying vec3 viewNormal;
		varying vec3 toCamera;

		void main() {
			float facing = max(dot(normalize(viewNormal), normalize(toCamera)), 0.0);
			float radius = sqrt(max(0.0, 1.0 - facing * facing));
			float rim = smoothstep(0.46, 0.99, radius);
			gl_FragColor = vec4(mix(coreColor, rimColor, rim), 1.0);
			#include <colorspace_fragment>
		}
	`,
});
const logicSelectedMaterial = logicObjectMaterial.clone();
logicSelectedMaterial.uniforms.coreColor.value.setHex(0xe8f2ff);
logicSelectedMaterial.uniforms.rimColor.value.setHex(0xffffff);

function makeSizeHaloTexture(): THREE.CanvasTexture {
	const canvas = document.createElement("canvas");
	canvas.width = canvas.height = 128;
	const ctx = canvas.getContext("2d")!;
	ctx.beginPath();
	ctx.arc(64, 64, 62, 0, Math.PI * 2);
	ctx.fillStyle = "rgba(255,255,255,0.16)";
	ctx.fill();
	ctx.strokeStyle = "rgba(255,255,255,0.52)";
	ctx.lineWidth = 3;
	ctx.stroke();
	const texture = new THREE.CanvasTexture(canvas);
	texture.colorSpace = THREE.SRGBColorSpace;
	return texture;
}

export interface ObjectsLayer {
	update: (
		objects: LiveObj[] | null,
		ctx: {
			mode: MonitorMode;
			isLogic: boolean;
			half: { x: number; y: number; z: number };
			showLabels: boolean;
			showDrop: boolean;
			roomToScene: (pos: [number, number, number]) => [number, number, number];
		},
	) => void;
	setSelectedObject: (id: number | null) => number | null;
	selectedObject: () => number | null;
	updateSelectionHalo: (camQuaternion: THREE.Quaternion) => boolean;
	positionLabels: (camQuaternion: THREE.Quaternion, mode: MonitorMode) => void;
}

export function createObjectsLayer(scene: THREE.Scene, markDirty: () => void): ObjectsLayer {
	const objNodes = new Map<number, ObjNode>();
	let latestObjects: LiveObj[] = [];
	let selectedId: number | null = null;
	const seen = new Set<number>();
	const screenDown = new THREE.Vector3();

	const sizeHaloTexture = makeSizeHaloTexture();
	const selectionHalo = new THREE.Mesh(
		new THREE.RingGeometry(0.119, SELECTION_RADIUS, 40),
		new THREE.MeshBasicMaterial({
			color: SELECTED_OBJECT_COLOR,
			side: THREE.DoubleSide,
			transparent: true,
			opacity: 0.92,
			depthWrite: false,
		}),
	);
	selectionHalo.visible = false;
	selectionHalo.renderOrder = 8;
	scene.add(selectionHalo);

	function getOrCreateObj(id: number): ObjNode {
		const existing = objNodes.get(id);
		if (existing) return existing;

		const color = new THREE.Color(RAINBOW[id % RAINBOW.length]);
		const studioMaterial = new THREE.MeshPhongMaterial({
			color,
			emissive: color,
			emissiveIntensity: 0.12,
			specular: 0x141414,
			shininess: 24,
			transparent: true,
		});
		const sphere = new THREE.Mesh(studioObjectGeometry, studioMaterial);
		sphere.renderOrder = 5;
		scene.add(sphere);

		const sizeHalo = new THREE.Sprite(
			new THREE.SpriteMaterial({
				map: sizeHaloTexture,
				transparent: true,
				depthWrite: false,
			}),
		);
		sizeHalo.renderOrder = 4;
		sizeHalo.visible = false;
		scene.add(sizeHalo);

		const label = makeTextSprite(String(id + 1), 0.32);
		const labelMap = label.material.map;
		const compactLabelMap = makeTextTexture(String(id + 1), "compact");
		label.renderOrder = 10;
		scene.add(label);

		const dropGeo = new THREE.BufferGeometry().setFromPoints([
			new THREE.Vector3(),
			new THREE.Vector3(),
		]);
		const drop = new THREE.Line(
			dropGeo,
			new THREE.LineDashedMaterial({
				color,
				dashSize: 0.08,
				gapSize: 0.06,
				transparent: true,
				opacity: 0.55,
			}),
		);
		drop.renderOrder = 2;
		scene.add(drop);

		const ring = new THREE.Mesh(
			new THREE.RingGeometry(0.055, 0.085, 28),
			new THREE.MeshBasicMaterial({
				color,
				transparent: true,
				opacity: 0.65,
				side: THREE.DoubleSide,
				depthWrite: false,
			}),
		);
		ring.rotation.x = -Math.PI / 2;
		ring.renderOrder = 2;
		scene.add(ring);

		const node = {
			sphere,
			studioMaterial,
			sizeHalo,
			label,
			labelMap,
			compactLabelMap,
			drop,
			ring,
			color,
		};
		objNodes.set(id, node);
		return node;
	}

	function update(
		objects: LiveObj[] | null,
		{
			mode,
			isLogic,
			half,
			showLabels,
			showDrop,
			roomToScene,
		}: {
			mode: MonitorMode;
			isLogic: boolean;
			half: { x: number; y: number; z: number };
			showLabels: boolean;
			showDrop: boolean;
			roomToScene: (pos: [number, number, number]) => [number, number, number];
		},
	): void {
		if (objects !== null) latestObjects = objects;
		markDirty();
		const isSpherical = mode === "spherical";
		const isStudio = !isLogic && !isSpherical;
		selectionHalo.visible = false;
		seen.clear();
		const floor = -half.y + ROOM_CLEARANCE;
		for (const o of latestObjects) {
			seen.add(o.id);
			const node = getOrCreateObj(o.id);
			const selected = o.id === selectedId;
			const audible = o.active && (isStudio ? o.db >= STUDIO_SIGNAL_FLOOR_DB : o.db > -80);
			const highlighted = selected || audible;
			node.sphere.visible = isStudio || highlighted;
			node.label.visible = !isLogic && (selected || ((isStudio || audible) && showLabels));
			node.drop.visible = node.ring.visible = highlighted && showDrop && !isSpherical;
			const size = THREE.MathUtils.clamp(o.size ?? 0, 0, 1);
			node.sizeHalo.visible = !isSpherical && node.sphere.visible && size > 0;
			if (!node.sphere.visible) continue;

			const norm = dbToNorm(o.db, isStudio ? STUDIO_SIGNAL_FLOOR_DB : -60, -5);
			const scale = isSpherical ? 0.85 + 0.45 * norm + (selected ? 0.12 : 0) : 1;
			let color = selected ? SELECTED_OBJECT_COLOR : isLogic ? LOGIC_RIM_COLOR : node.color;
			if (isStudio) {
				color = selected
					? STUDIO_SELECTED_COLOR
					: studioSignalColor.lerpColors(STUDIO_QUIET_COLOR, STUDIO_LOUD_COLOR, norm);
			}
			const shape = isLogic ? logicObjectGeometry : studioObjectGeometry;
			if (node.sphere.geometry !== shape) node.sphere.geometry = shape;
			const radius = node.sphere.geometry.parameters.radius * scale;

			const position = node.sphere.position;
			position.set(...roomToScene([o.x, o.y, o.z]));
			if (!isSpherical) {
				const inset = radius + ROOM_CLEARANCE;
				position.x = THREE.MathUtils.clamp(position.x, -half.x + inset, half.x - inset);
				position.y = THREE.MathUtils.clamp(position.y, -half.y + inset, half.y - inset);
				position.z = THREE.MathUtils.clamp(position.z, -half.z + inset, half.z - inset);
			}
			node.sphere.scale.setScalar(scale);
			if (node.sizeHalo.visible) {
				node.sizeHalo.position.copy(position);
				node.sizeHalo.scale.setScalar(2 * radius * (1 + SIZE_HALO_RADIUS_GAIN * size));
				node.sizeHalo.material.color.copy(highlighted ? color : STUDIO_IDLE_COLOR);
				node.sizeHalo.material.opacity = isLogic ? 0.65 : highlighted ? 1 : 0.45;
			}
			if (node.label.visible) {
				const labelHeight = isStudio ? 0.27 : 0.32;
				node.label.scale.set(labelHeight * 1.5, labelHeight, 1);
				const map = isSpherical ? node.labelMap : node.compactLabelMap;
				if (node.label.material.map !== map) node.label.material.map = map;
				node.label.material.opacity = highlighted ? 1 : 0.45;
			}
			if (isLogic) {
				node.sphere.material = selected ? logicSelectedMaterial : logicObjectMaterial;
			} else if (isStudio && !highlighted) {
				node.sphere.material = studioIdleMaterial;
			} else {
				node.sphere.material = node.studioMaterial;
				node.studioMaterial.color.copy(color);
				node.studioMaterial.emissive.copy(color);
				node.studioMaterial.emissiveIntensity = isStudio ? 0.24 : selected ? 0.65 : 0.08 + 0.65 * norm;
			}

			if (selected) {
				selectionHalo.visible = true;
				selectionHalo.material.color.copy(color);
				selectionHalo.position.copy(position);
				selectionHalo.scale.setScalar(radius / OBJECT_RADIUS);
			}

			if (node.drop.visible) {
				const { x, y, z } = position;
				(node.drop.material as THREE.LineDashedMaterial).color.copy(color);
				(node.ring.material as THREE.MeshBasicMaterial).color.copy(color);
				const posAttr = node.drop.geometry.getAttribute("position") as THREE.BufferAttribute;
				posAttr.setXYZ(0, x, y, z);
				posAttr.setXYZ(1, x, floor, z);
				posAttr.needsUpdate = true;
				node.drop.computeLineDistances();
				node.ring.position.set(x, floor, z);
			}
		}
		for (const [id, node] of objNodes) {
			if (!seen.has(id)) {
				node.sphere.visible = false;
				node.sizeHalo.visible = false;
				node.label.visible = false;
				node.drop.visible = false;
				node.ring.visible = false;
			}
		}
	}

	function setSelectedObject(id: number | null): number | null {
		selectedId = id;
		return selectedId;
	}

	function updateSelectionHalo(camQuaternion: THREE.Quaternion): boolean {
		if (!selectionHalo.visible) return false;
		selectionHalo.quaternion.copy(camQuaternion);
		return true;
	}

	function positionLabels(camQuaternion: THREE.Quaternion, mode: MonitorMode): void {
		// Move in camera space so the labels stay below their spheres in every view.
		screenDown.set(0, -1, 0).applyQuaternion(camQuaternion);
		const labelGap = mode === "room" ? 0.26 : 0.32;
		for (const [id, { sphere, label }] of objNodes) {
			if (!label.visible) continue;
			const radius =
				id === selectedId
					? SELECTION_RADIUS * selectionHalo.scale.x
					: sphere.geometry.parameters.radius * sphere.scale.x;
			const offset = radius + label.scale.y * labelGap;
			label.position.copy(sphere.position).addScaledVector(screenDown, offset);
		}
	}

	return {
		update,
		setSelectedObject,
		selectedObject: () => selectedId,
		updateSelectionHalo,
		positionLabels,
	};
}
