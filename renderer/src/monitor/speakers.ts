/** Speaker markers, labels, and level-reactive illumination for the live monitor. */

import * as THREE from "three";
import { dbToNorm, type LayerBand, makeTextSprite } from "../shared/spatial";
import type { LiveSpeaker, MonitorMode } from "./protocol";

interface SpkNode {
	mesh: THREE.Mesh<THREE.BufferGeometry, THREE.MeshPhongMaterial>;
	label: THREE.Sprite;
	spec: LiveSpeaker;
}

const LAYER_COLORS: Record<LayerBand, number> = {
	upper: 0x6cc8ff,
	middle: 0x62b4f2,
	lower: 0x4b93c8,
};

const speakerBox = new THREE.BoxGeometry(0.13, 0.13, 0.13);
const speakerSphere = new THREE.SphereGeometry(0.085, 22, 22);

export interface SpeakersLayer {
	setSpeakers: (
		speakers: LiveSpeaker[],
		mode: MonitorMode,
		project: (pos: [number, number, number]) => [number, number, number],
		showSpeakers: boolean,
		showLabels: boolean,
		isLogic: boolean,
		layers: Record<LayerBand, boolean>,
	) => void;
	reposition: (project: (pos: [number, number, number]) => [number, number, number]) => void;
	syncVisibility: (
		mode: MonitorMode,
		showSpeakers: boolean,
		showLabels: boolean,
		isLogic: boolean,
		layers: Record<LayerBand, boolean>,
	) => void;
	updateLevels: (chLevels: number[], mode: MonitorMode) => void;
}

export function createSpeakersLayer(
	scene: THREE.Scene,
	markDirty: () => void,
): SpeakersLayer {
	const spkNodes: SpkNode[] = [];
	const spkGroup = new THREE.Group();
	scene.add(spkGroup);

	function positionSpeaker(
		{ mesh, label, spec }: SpkNode,
		project: (pos: [number, number, number]) => [number, number, number],
	): void {
		const [x, y, z] = project(spec.position);
		mesh.position.set(x, y, z);
		label.position.set(x, y + 0.16, z);
	}

	function syncVisibility(
		mode: MonitorMode,
		showSpeakers: boolean,
		showLabels: boolean,
		isLogic: boolean,
		layers: Record<LayerBand, boolean>,
	): void {
		const isSpherical = mode === "spherical";
		const showSpeakerLabels = isSpherical || isLogic || showLabels;
		spkGroup.visible = isSpherical || showSpeakers;
		for (const node of spkNodes) {
			const vis = !isSpherical || layers[node.spec.layer];
			node.mesh.visible = vis;
			node.label.visible = vis && showSpeakerLabels;
		}
		markDirty();
	}

	function setSpeakers(
		speakers: LiveSpeaker[],
		mode: MonitorMode,
		project: (pos: [number, number, number]) => [number, number, number],
		showSpeakers: boolean,
		showLabels: boolean,
		isLogic: boolean,
		layers: Record<LayerBand, boolean>,
	): void {
		for (const { mesh, label } of spkNodes) {
			mesh.material.dispose();
			label.material.map?.dispose();
			label.material.dispose();
		}
		spkGroup.clear();
		spkNodes.length = 0;
		const isSpherical = mode === "spherical";
		for (const s of speakers) {
			const mat = new THREE.MeshPhongMaterial({
				color: isSpherical ? LAYER_COLORS[s.layer] : 0x6c8eb0,
				emissive: 0x1d344d,
				emissiveIntensity: 0.25,
				specular: 0x222222,
				shininess: 24,
				transparent: true,
				opacity: isSpherical ? 0.65 : 0.85,
			});
			const mesh = new THREE.Mesh(isSpherical ? speakerSphere : speakerBox, mat);
			spkGroup.add(mesh);

			const label = makeTextSprite(s.name, 0.24);
			label.renderOrder = 10;
			spkGroup.add(label);

			const node = { mesh, label, spec: s };
			positionSpeaker(node, project);
			spkNodes.push(node);
		}
		syncVisibility(mode, showSpeakers, showLabels, isLogic, layers);
		markDirty();
	}

	function reposition(project: (pos: [number, number, number]) => [number, number, number]): void {
		for (const node of spkNodes) positionSpeaker(node, project);
	}

	function updateLevels(chLevels: number[], mode: MonitorMode): void {
		const isSpherical = mode === "spherical";
		for (const node of spkNodes) {
			const db = chLevels[node.spec.channel] ?? -96;
			const norm = dbToNorm(db, -60, -5);
			const active = db > -60;
			const mat = node.mesh.material;
			mat.emissiveIntensity = active ? 0.35 + 1.35 * norm : 0.12;
			mat.opacity = isSpherical ? (active ? 0.96 : 0.35) : 0.85;
			node.mesh.scale.setScalar(isSpherical && active ? 0.95 + 0.55 * norm : 1.0);
		}
	}

	return { setSpeakers, reposition, syncVisibility, updateLevels };
}
